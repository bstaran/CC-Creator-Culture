package com.sub9.productservice.category.infrastructure.persistence.query.repository;

import com.sub9.productservice.category.application.query.port.out.CategoryQueryRepository;
import com.sub9.productservice.category.domain.entity.Category;
import com.sub9.productservice.category.domain.entity.CategoryHashtag;
import com.sub9.productservice.category.domain.entity.Hashtag;
import com.sub9.productservice.category.domain.entity.HashtagProduct;
import com.sub9.productservice.category.domain.model.CategoryHashtagMatchType;
import com.sub9.productservice.category.domain.model.CategoryHashtagStatus;
import com.sub9.productservice.category.presentation.query.dto.CategoryResponse;
import com.sub9.productservice.category.presentation.query.dto.HashtagResponse;
import com.sub9.productservice.category.presentation.query.dto.ProductCategoryIdsResponse;
import com.sub9.productservice.support.AbstractIntegrationTest;
import jakarta.persistence.EntityManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 이슈 #8 리팩토링 전 CategoryQueryRepositoryImpl의 현재 동작을 고정하는 특성 테스트.
 * 다른 통합 테스트가 같은 DB에 데이터를 남길 수 있으므로, 이름은 테스트마다 고유한 접두어로 만들고
 * 결과는 이 테스트가 만든 식별자 범위에서만 검증한다.
 */
@Transactional
@SpringBootTest
@DisplayName("CategoryQueryRepositoryImpl 특성 테스트")
class CategoryQueryRepositoryImplCharacterizationTest extends AbstractIntegrationTest {

    @Autowired
    private CategoryQueryRepository categoryQueryRepository;

    @Autowired
    private EntityManager entityManager;

    private String prefix;

    @BeforeEach
    void setUp() {
        prefix = "chr" + UUID.randomUUID().toString().substring(0, 8);
    }

    private Category activeCategory(String suffix) {
        Category category = Category.create(prefix + "-" + suffix, suffix + " 설명");
        entityManager.persist(category);
        return category;
    }

    private Category deletedCategory(String suffix) {
        Category category = Category.create(prefix + "-" + suffix, null);
        category.delete(UUID.randomUUID());
        entityManager.persist(category);
        return category;
    }

    private Category inactiveCategory(String suffix) {
        Category category = Category.create(prefix + "-" + suffix, null);
        category.inactivate();
        entityManager.persist(category);
        return category;
    }

    private Category mergedCategory(String suffix, UUID targetId) {
        Category category = Category.create(prefix + "-" + suffix, null);
        category.mergeInto(targetId);
        entityManager.persist(category);
        return category;
    }

    private Hashtag hashtag(String suffix) {
        Hashtag hashtag = Hashtag.create(prefix + "-" + suffix);
        entityManager.persist(hashtag);
        return hashtag;
    }

    private CategoryHashtag link(Category category, Hashtag hashtag, CategoryHashtagStatus status) {
        CategoryHashtag link = CategoryHashtag.create(category, hashtag, CategoryHashtagMatchType.MANUAL, status, 1.0);
        entityManager.persist(link);
        return link;
    }

    private void flushAndClear() {
        entityManager.flush();
        entityManager.clear();
    }

    private static List<UUID> categoryIdsOf(List<ProductCategoryIdsResponse> result, UUID productId) {
        return result.stream()
                .filter(response -> response.productId().equals(productId))
                .findFirst()
                .orElseThrow()
                .categoryIds();
    }

    private void setHashtagCreatedAt(Hashtag hashtag, Instant createdAt) {
        entityManager.createNativeQuery("UPDATE p_hashtags SET created_at = :createdAt WHERE id = :id")
                .setParameter("createdAt", Timestamp.from(createdAt))
                .setParameter("id", hashtag.getId())
                .executeUpdate();
    }

    @Nested
    @DisplayName("searchCategories")
    class SearchCategories {

        private Category a;
        private Category b;
        private Category c;
        private Category deleted;
        private Category inactive;
        private Category merged;

        @BeforeEach
        void setUpCategories() {
            a = activeCategory("a");
            b = activeCategory("b");
            c = activeCategory("c");
            deleted = deletedCategory("d");
            inactive = inactiveCategory("e");
            merged = mergedCategory("f", a.getId());
            // 키워드와 맞지 않는 활성 카테고리. 카운트 쿼리에도 키워드 조건이 걸리는지 데이터와 무관하게 확인한다
            entityManager.persist(Category.create("nomatch" + UUID.randomUUID(), null));
            flushAndClear();
        }

        @Test
        @DisplayName("키워드는 이름 중간의 부분 문자열과도 대소문자를 무시하고 일치하며 카운트도 같은 조건이다")
        void keywordMatchesSubstringIgnoringCase() {
            Page<CategoryResponse> page = categoryQueryRepository.searchCategories(
                    prefix.substring(3).toUpperCase() + "-", PageRequest.of(0, 2, Sort.by("name")));

            assertThat(page.getContent()).extracting(CategoryResponse::id).containsExactly(a.getId(), b.getId());
            assertThat(page.getTotalElements()).isEqualTo(3);
        }

        @Test
        @DisplayName("키워드는 대소문자를 무시하고, 삭제/비활성/병합 카테고리는 제외한다")
        void excludesDeletedInactiveAndMergedCategories() {
            Page<CategoryResponse> page = categoryQueryRepository.searchCategories(
                    prefix.toUpperCase(), PageRequest.of(0, 10, Sort.by("name")));

            assertThat(page.getContent()).containsExactly(
                    new CategoryResponse(a.getId(), prefix + "-a", "a 설명"),
                    new CategoryResponse(b.getId(), prefix + "-b", "b 설명"),
                    new CategoryResponse(c.getId(), prefix + "-c", "c 설명"));
            assertThat(page.getTotalElements()).isEqualTo(3);
            assertThat(page.getTotalPages()).isEqualTo(1);
        }

        @Test
        @DisplayName("첫 페이지가 가득 차면 카운트 쿼리로 전체 개수를 구한다")
        void firstFullPageUsesCount() {
            Page<CategoryResponse> page = categoryQueryRepository.searchCategories(
                    prefix, PageRequest.of(0, 2, Sort.by("name")));

            assertThat(page.getContent()).extracting(CategoryResponse::id).containsExactly(a.getId(), b.getId());
            assertThat(page.getTotalElements()).isEqualTo(3);
            assertThat(page.getTotalPages()).isEqualTo(2);
            assertThat(page.hasNext()).isTrue();
        }

        @Test
        @DisplayName("마지막 페이지는 남은 항목만 반환하고 전체 개수는 그대로다")
        void lastPartialPage() {
            Page<CategoryResponse> page = categoryQueryRepository.searchCategories(
                    prefix, PageRequest.of(1, 2, Sort.by("name")));

            assertThat(page.getContent()).extracting(CategoryResponse::id).containsExactly(c.getId());
            assertThat(page.getTotalElements()).isEqualTo(3);
            assertThat(page.hasNext()).isFalse();
        }

        @Test
        @DisplayName("범위를 넘는 페이지는 빈 내용과 전체 개수를 반환한다")
        void pageBeyondRangeReturnsEmptyContentWithTotal() {
            Page<CategoryResponse> page = categoryQueryRepository.searchCategories(
                    prefix, PageRequest.of(5, 2, Sort.by("name")));

            assertThat(page.getContent()).isEmpty();
            assertThat(page.getTotalElements()).isEqualTo(3);
        }

        @Test
        @DisplayName("정렬 방향을 따른다")
        void followsSortDirection() {
            Page<CategoryResponse> page = categoryQueryRepository.searchCategories(
                    prefix, PageRequest.of(0, 2, Sort.by(Sort.Direction.DESC, "name")));

            assertThat(page.getContent()).extracting(CategoryResponse::id).containsExactly(c.getId(), b.getId());
            assertThat(page.getTotalElements()).isEqualTo(3);
        }

        @Test
        @DisplayName("키워드가 없거나 공백이면 이름 조건 없이 활성 카테고리를 모두 대상으로 한다")
        void blankKeywordAppliesNoNameFilter() {
            for (String keyword : new String[]{null, "", "  "}) {
                Page<CategoryResponse> page = categoryQueryRepository.searchCategories(
                        keyword, PageRequest.of(0, 100_000));

                assertThat(page.getContent()).extracting(CategoryResponse::id)
                        .contains(a.getId(), b.getId(), c.getId())
                        .doesNotContain(deleted.getId(), inactive.getId(), merged.getId());
                assertThat(page.getTotalElements()).isEqualTo(page.getContent().size());

                // 첫 페이지가 가득 차서 카운트 쿼리가 실행되는 경로도 같은 전체 개수를 낸다
                Page<CategoryResponse> small = categoryQueryRepository.searchCategories(
                        keyword, PageRequest.of(0, 1));
                assertThat(small.getContent()).hasSize(1);
                assertThat(small.getTotalElements()).isEqualTo(page.getContent().size());
            }
        }

        @Test
        @DisplayName("일치하는 카테고리가 없으면 빈 페이지다")
        void noMatchReturnsEmptyPage() {
            Page<CategoryResponse> page = categoryQueryRepository.searchCategories(
                    prefix + "-none", PageRequest.of(0, 10));

            assertThat(page.getContent()).isEmpty();
            assertThat(page.getTotalElements()).isZero();
        }
    }

    @Nested
    @DisplayName("findById")
    class FindById {

        @Test
        @DisplayName("활성 카테고리만 조회되고 삭제/비활성/병합/없는 카테고리는 비어 있다")
        void returnsOnlyActiveCategory() {
            Category active = activeCategory("a");
            Category deleted = deletedCategory("d");
            Category inactive = inactiveCategory("e");
            Category merged = mergedCategory("f", active.getId());
            flushAndClear();

            assertThat(categoryQueryRepository.findById(active.getId()))
                    .contains(new CategoryResponse(active.getId(), prefix + "-a", "a 설명"));
            assertThat(categoryQueryRepository.findById(deleted.getId())).isEmpty();
            assertThat(categoryQueryRepository.findById(inactive.getId())).isEmpty();
            assertThat(categoryQueryRepository.findById(merged.getId())).isEmpty();
            assertThat(categoryQueryRepository.findById(UUID.randomUUID())).isEmpty();
        }
    }

    @Nested
    @DisplayName("searchCategoriesByIds")
    class SearchCategoriesByIds {

        @Test
        @DisplayName("빈 목록이면 빈 결과다")
        void emptyIdsReturnEmpty() {
            assertThat(categoryQueryRepository.searchCategoriesByIds(List.of())).isEmpty();
        }

        @Test
        @DisplayName("주어진 식별자 중 활성 카테고리만 반환한다")
        void returnsOnlyActiveCategories() {
            Category a = activeCategory("a");
            Category b = activeCategory("b");
            Category deleted = deletedCategory("d");
            Category inactive = inactiveCategory("e");
            Category merged = mergedCategory("f", a.getId());
            activeCategory("not-requested");
            flushAndClear();

            List<CategoryResponse> result = categoryQueryRepository.searchCategoriesByIds(List.of(
                    a.getId(), b.getId(), deleted.getId(), inactive.getId(), merged.getId(), UUID.randomUUID()));

            assertThat(result).containsExactlyInAnyOrder(
                    new CategoryResponse(a.getId(), prefix + "-a", "a 설명"),
                    new CategoryResponse(b.getId(), prefix + "-b", "b 설명"));
        }
    }

    @Nested
    @DisplayName("findHashtagsByCategoryId")
    class FindHashtagsByCategoryId {

        private Category category;
        private Hashtag h1;
        private Hashtag h2;
        private Hashtag h3;

        @BeforeEach
        void setUpHashtags() {
            category = activeCategory("cat");
            Category other = activeCategory("other");

            h1 = hashtag("h1");
            h2 = hashtag("h2");
            h3 = hashtag("h3");
            link(category, h1, CategoryHashtagStatus.MERGED);
            link(category, h2, CategoryHashtagStatus.MERGED);
            link(category, h3, CategoryHashtagStatus.MERGED);

            Hashtag pending = hashtag("pending");
            link(category, pending, CategoryHashtagStatus.PENDING_APPROVAL);
            Hashtag rejected = hashtag("rejected");
            link(category, rejected, CategoryHashtagStatus.REJECTED);

            Hashtag linkDeleted = hashtag("link-deleted");
            CategoryHashtag deletedLink = CategoryHashtag.create(
                    category, linkDeleted, CategoryHashtagMatchType.MANUAL, CategoryHashtagStatus.MERGED, 1.0);
            deletedLink.delete(UUID.randomUUID());
            entityManager.persist(deletedLink);

            Hashtag hashtagDeleted = Hashtag.create(prefix + "-hashtag-deleted");
            hashtagDeleted.delete(UUID.randomUUID());
            entityManager.persist(hashtagDeleted);
            link(category, hashtagDeleted, CategoryHashtagStatus.MERGED);

            Hashtag otherCategoryHashtag = hashtag("other-category");
            link(other, otherCategoryHashtag, CategoryHashtagStatus.MERGED);
            entityManager.flush();

            Instant base = Instant.parse("2026-01-01T00:00:00Z");
            // 생성일 순서(h2 < h3 < h1)를 이름 순서(h1 < h2 < h3)와 다르게 두어 정렬 기준을 구분한다
            setHashtagCreatedAt(h1, base.plusSeconds(120));
            setHashtagCreatedAt(h2, base);
            setHashtagCreatedAt(h3, base.plusSeconds(60));
            flushAndClear();
        }

        @Test
        @DisplayName("비페이징 조회는 MERGED 연결의 삭제되지 않은 해시태그를 생성일 내림차순으로 반환한다")
        void listReturnsMergedHashtagsByCreatedAtDesc() {
            List<HashtagResponse> result = categoryQueryRepository.findHashtagsByCategoryId(category.getId());

            assertThat(result).containsExactly(
                    new HashtagResponse(h1.getId(), prefix + "-h1", 0L),
                    new HashtagResponse(h3.getId(), prefix + "-h3", 0L),
                    new HashtagResponse(h2.getId(), prefix + "-h2", 0L));
        }

        @Test
        @DisplayName("카테고리 상태는 보지 않아서 비활성 카테고리의 해시태그도 조회된다")
        void ignoresCategoryStatus() {
            Category inactive = inactiveCategory("inactive-cat");
            Hashtag h = hashtag("of-inactive");
            link(inactive, h, CategoryHashtagStatus.MERGED);
            flushAndClear();

            assertThat(categoryQueryRepository.findHashtagsByCategoryId(inactive.getId()))
                    .extracting(HashtagResponse::id).containsExactly(h.getId());
            assertThat(categoryQueryRepository.findHashtagsByCategoryId(inactive.getId(), PageRequest.of(0, 10))
                    .getContent()).extracting(HashtagResponse::id).containsExactly(h.getId());
        }

        @Test
        @DisplayName("연결이 없는 카테고리는 빈 결과다")
        void unknownCategoryReturnsEmpty() {
            UUID unknown = UUID.randomUUID();

            assertThat(categoryQueryRepository.findHashtagsByCategoryId(unknown)).isEmpty();
            Page<HashtagResponse> page = categoryQueryRepository.findHashtagsByCategoryId(unknown, PageRequest.of(0, 10));
            assertThat(page.getContent()).isEmpty();
            assertThat(page.getTotalElements()).isZero();
        }

        @Test
        @DisplayName("페이징 조회의 첫 페이지는 요청 정렬을 따르고 카운트는 같은 조건이다")
        void pagedFirstPage() {
            Page<HashtagResponse> page = categoryQueryRepository.findHashtagsByCategoryId(
                    category.getId(), PageRequest.of(0, 2, Sort.by("name")));

            assertThat(page.getContent()).extracting(HashtagResponse::id).containsExactly(h1.getId(), h2.getId());
            assertThat(page.getTotalElements()).isEqualTo(3);
            assertThat(page.getTotalPages()).isEqualTo(2);
        }

        @Test
        @DisplayName("페이징 조회의 마지막 페이지와 범위 밖 페이지")
        void pagedLastAndBeyondPages() {
            Page<HashtagResponse> last = categoryQueryRepository.findHashtagsByCategoryId(
                    category.getId(), PageRequest.of(1, 2, Sort.by("name")));
            Page<HashtagResponse> beyond = categoryQueryRepository.findHashtagsByCategoryId(
                    category.getId(), PageRequest.of(3, 2, Sort.by("name")));

            assertThat(last.getContent()).extracting(HashtagResponse::id).containsExactly(h3.getId());
            assertThat(last.getTotalElements()).isEqualTo(3);
            assertThat(beyond.getContent()).isEmpty();
            assertThat(beyond.getTotalElements()).isEqualTo(3);
        }

        @Test
        @DisplayName("페이징 조회는 정렬 방향과 생성일 정렬도 따른다")
        void pagedFollowsSort() {
            Page<HashtagResponse> byNameDesc = categoryQueryRepository.findHashtagsByCategoryId(
                    category.getId(), PageRequest.of(0, 3, Sort.by(Sort.Direction.DESC, "name")));
            Page<HashtagResponse> byCreatedAtAsc = categoryQueryRepository.findHashtagsByCategoryId(
                    category.getId(), PageRequest.of(0, 3, Sort.by("createdAt")));

            assertThat(byNameDesc.getContent()).extracting(HashtagResponse::id)
                    .containsExactly(h3.getId(), h2.getId(), h1.getId());
            assertThat(byCreatedAtAsc.getContent()).extracting(HashtagResponse::id)
                    .containsExactly(h2.getId(), h3.getId(), h1.getId());
        }
    }

    @Nested
    @DisplayName("findCategoryIdsByProductIds")
    class FindCategoryIdsByProductIds {

        @Test
        @DisplayName("빈 목록이면 빈 결과다")
        void emptyIdsReturnEmpty() {
            assertThat(categoryQueryRepository.findCategoryIdsByProductIds(List.of())).isEmpty();
        }

        @Test
        @DisplayName("MERGED 연결과 활성 카테고리만 따라가고, 같은 카테고리는 한 번만 담는다")
        void derivesActiveCategoriesThroughMergedLinks() {
            UUID p1 = UUID.randomUUID();
            UUID p2 = UUID.randomUUID();
            UUID p3 = UUID.randomUUID();

            Category cat1 = activeCategory("cat1");
            Category cat2 = activeCategory("cat2");
            Category deleted = deletedCategory("deleted");
            Category inactive = inactiveCategory("inactive");

            Hashtag hA = hashtag("hA");
            Hashtag hB = hashtag("hB");
            link(cat1, hA, CategoryHashtagStatus.MERGED);
            link(cat2, hA, CategoryHashtagStatus.MERGED);
            link(cat1, hB, CategoryHashtagStatus.MERGED);
            entityManager.persist(HashtagProduct.create(hA, p1));
            entityManager.persist(HashtagProduct.create(hB, p1));

            Hashtag hC = hashtag("hC");
            link(deleted, hC, CategoryHashtagStatus.MERGED);
            link(inactive, hC, CategoryHashtagStatus.MERGED);
            link(cat1, hC, CategoryHashtagStatus.PENDING_APPROVAL);
            CategoryHashtag deletedLink = CategoryHashtag.create(
                    cat2, hC, CategoryHashtagMatchType.MANUAL, CategoryHashtagStatus.MERGED, 1.0);
            deletedLink.delete(UUID.randomUUID());
            entityManager.persist(deletedLink);
            entityManager.persist(HashtagProduct.create(hC, p2));

            UUID p4 = UUID.randomUUID();
            Hashtag hD = hashtag("hD");
            link(cat2, hD, CategoryHashtagStatus.MERGED);
            entityManager.persist(HashtagProduct.create(hD, p4));

            HashtagProduct deletedHashtagProduct = HashtagProduct.create(hA, p3);
            deletedHashtagProduct.delete(UUID.randomUUID());
            entityManager.persist(deletedHashtagProduct);
            flushAndClear();

            List<ProductCategoryIdsResponse> result =
                    categoryQueryRepository.findCategoryIdsByProductIds(List.of(p1, p2, p3, p4, UUID.randomUUID()));

            assertThat(result).extracting(ProductCategoryIdsResponse::productId).containsExactlyInAnyOrder(p1, p4);
            assertThat(categoryIdsOf(result, p1)).containsExactlyInAnyOrder(cat1.getId(), cat2.getId());
            assertThat(categoryIdsOf(result, p4)).containsExactly(cat2.getId());
        }

        @Test
        @DisplayName("해시태그 자체의 삭제 여부는 보지 않는다")
        void ignoresHashtagDeletion() {
            UUID productId = UUID.randomUUID();
            Category category = activeCategory("cat");
            Hashtag deletedHashtag = Hashtag.create(prefix + "-deleted-hashtag");
            deletedHashtag.delete(UUID.randomUUID());
            entityManager.persist(deletedHashtag);
            link(category, deletedHashtag, CategoryHashtagStatus.MERGED);
            entityManager.persist(HashtagProduct.create(deletedHashtag, productId));
            flushAndClear();

            assertThat(categoryQueryRepository.findCategoryIdsByProductIds(List.of(productId)))
                    .containsExactly(new ProductCategoryIdsResponse(productId, List.of(category.getId())));
        }
    }
}
