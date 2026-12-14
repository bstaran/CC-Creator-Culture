package com.sub9.productservice.product.infrastructure.persistence.query;

import static org.assertj.core.api.Assertions.assertThat;

import com.sub9.productservice.common.security.CustomAuthenticationToken;
import com.sub9.productservice.product.application.port.out.product.ProductQueryRepository;
import com.sub9.productservice.product.application.query.dto.ProductInfo;
import com.sub9.productservice.product.application.query.dto.SkuInfo;
import com.sub9.productservice.product.domain.model.Product;
import com.sub9.productservice.product.domain.model.ProductStatus;
import com.sub9.productservice.product.domain.model.Sku;
import com.sub9.productservice.product.domain.model.Stock;
import com.sub9.productservice.support.AbstractIntegrationTest;
import jakarta.persistence.EntityManager;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.transaction.annotation.Transactional;

/**
 * 이슈 #8 리팩토링 전 ProductQueryRepositoryImpl의 삭제 조건과 검색 페이징 동작을 고정하는 특성 테스트. 다른 통합 테스트가 같은 DB에
 * 데이터를 남길 수 있으므로 상품 이름은 테스트마다 고유한 접두어로 만든다.
 */
@Transactional
@SpringBootTest
@DisplayName("ProductQueryRepositoryImpl 특성 테스트")
class ProductQueryRepositoryCharacterizationTest extends AbstractIntegrationTest {
  @Autowired ProductQueryRepository productQueryRepository;
  @Autowired EntityManager entityManager;

  private final UUID creatorId = UUID.randomUUID();
  private String prefix;

  @BeforeEach
  void setUp() {
    SecurityContextHolder.getContext()
        .setAuthentication(CustomAuthenticationToken.of(creatorId, "CREATOR"));
    prefix = "chr" + UUID.randomUUID().toString().substring(0, 8);
  }

  @AfterEach
  void tearDown() {
    SecurityContextHolder.clearContext();
  }

  private Product product(String suffix) {
    Product product = Product.create(creatorId, prefix + "-" + suffix, "설명");
    entityManager.persist(product);
    return product;
  }

  private Sku defaultSku(Product product, long price, int quantity) {
    Sku sku = Sku.create(product.getId(), "기본", price, true);
    entityManager.persist(sku);
    entityManager.persist(Stock.create(sku.getId(), quantity));
    return sku;
  }

  private void markDeleted(Product product) {
    entityManager
        .createQuery("UPDATE Product p SET p.deletedAt = CURRENT_TIMESTAMP WHERE p.id = :id")
        .setParameter("id", product.getId())
        .executeUpdate();
  }

  private void changeStatus(Product product, ProductStatus status) {
    entityManager
        .createQuery("UPDATE Product p SET p.status = :status WHERE p.id = :id")
        .setParameter("status", status)
        .setParameter("id", product.getId())
        .executeUpdate();
  }

  private void setCreatedAt(Product product, Instant createdAt) {
    entityManager
        .createNativeQuery("UPDATE p_products SET created_at = :createdAt WHERE id = :id")
        .setParameter("createdAt", Timestamp.from(createdAt))
        .setParameter("id", product.getId())
        .executeUpdate();
  }

  private Product unrelatedProduct() {
    Product product = Product.create(creatorId, "nomatch" + UUID.randomUUID(), "설명");
    entityManager.persist(product);
    defaultSku(product, 1000L, 1);
    return product;
  }

  private void flushAndClear() {
    entityManager.flush();
    entityManager.clear();
  }

  @Test
  @DisplayName("상품 검색은 삭제된 상품을 빼고 상태 순서, 생성일 내림차순으로 페이징하며 카운트도 같은 조건이다")
  void searchProductsExcludesDeletedAndPages() {
    Product first = product("first");
    defaultSku(first, 1000L, 1);
    Product second = product("second");
    defaultSku(second, 2000L, 2);
    Product inactive = product("inactive");
    defaultSku(inactive, 3000L, 3);
    Product suspended = product("suspended");
    defaultSku(suspended, 4000L, 4);
    Product deleted = product("deleted");
    defaultSku(deleted, 5000L, 5);
    // 키워드와 맞지 않는 상품. 카운트 쿼리에도 검색 조건이 걸리는지 데이터와 무관하게 확인한다
    unrelatedProduct();
    entityManager.flush();
    Instant base = Instant.parse("2026-01-01T00:00:00Z");
    setCreatedAt(first, base);
    setCreatedAt(second, base.plusSeconds(60));
    setCreatedAt(inactive, base.plusSeconds(120));
    setCreatedAt(suspended, base.plusSeconds(180));
    setCreatedAt(deleted, base.plusSeconds(240));
    changeStatus(inactive, ProductStatus.INACTIVE);
    changeStatus(suspended, ProductStatus.SUSPENDED);
    markDeleted(deleted);
    flushAndClear();

    Page<ProductInfo> page0 =
        productQueryRepository.searchProducts(prefix.toUpperCase(), Set.of(), PageRequest.of(0, 2));
    Page<ProductInfo> page1 =
        productQueryRepository.searchProducts(prefix, Set.of(), PageRequest.of(1, 2));
    Page<ProductInfo> beyond =
        productQueryRepository.searchProducts(prefix, Set.of(), PageRequest.of(5, 2));

    assertThat(page0.getContent())
        .extracting(ProductInfo::productId)
        .containsExactly(second.getId(), first.getId());
    assertThat(page0.getTotalElements()).isEqualTo(4);
    assertThat(page1.getContent())
        .extracting(ProductInfo::productId)
        .containsExactly(inactive.getId(), suspended.getId());
    assertThat(page1.getTotalElements()).isEqualTo(4);
    assertThat(beyond.getContent()).isEmpty();
    assertThat(beyond.getTotalElements()).isEqualTo(4);
  }

  @Test
  @DisplayName("메타데이터로 찾은 상품 식별자는 이름이 일치하지 않아도 OR 조건으로 포함하되 삭제된 상품은 뺀다")
  void searchProductsIncludesMetadataIdsButNotDeleted() {
    Product byName = product("by-name");
    defaultSku(byName, 1000L, 1);
    Product other = Product.create(creatorId, "other" + UUID.randomUUID(), "설명");
    entityManager.persist(other);
    defaultSku(other, 1000L, 1);
    Product otherDeleted = Product.create(creatorId, "other" + UUID.randomUUID(), "설명");
    entityManager.persist(otherDeleted);
    defaultSku(otherDeleted, 1000L, 1);
    unrelatedProduct();
    entityManager.flush();
    Instant base = Instant.parse("2026-01-01T00:00:00Z");
    setCreatedAt(byName, base);
    setCreatedAt(other, base.plusSeconds(60));
    markDeleted(otherDeleted);
    flushAndClear();

    Set<UUID> metadataProductIds = Set.of(other.getId(), otherDeleted.getId());
    Page<ProductInfo> page =
        productQueryRepository.searchProducts(prefix, metadataProductIds, PageRequest.of(0, 10));
    // 첫 페이지가 가득 차서 카운트 쿼리가 실행되는 경로
    Page<ProductInfo> firstOfOne =
        productQueryRepository.searchProducts(prefix, metadataProductIds, PageRequest.of(0, 1));

    assertThat(page.getContent())
        .extracting(ProductInfo::productId)
        .containsExactly(other.getId(), byName.getId());
    assertThat(page.getTotalElements()).isEqualTo(2);
    assertThat(firstOfOne.getContent())
        .extracting(ProductInfo::productId)
        .containsExactly(other.getId());
    assertThat(firstOfOne.getTotalElements()).isEqualTo(2);
  }

  @Test
  @DisplayName("식별자로 상품 목록을 조회할 때 삭제된 상품은 빠진다")
  void findProductsByIdsExcludesDeleted() {
    Product alive = product("alive");
    defaultSku(alive, 1500L, 7);
    Product deleted = product("deleted");
    defaultSku(deleted, 1500L, 7);
    entityManager.flush();
    markDeleted(deleted);
    flushAndClear();

    List<ProductInfo> result =
        productQueryRepository.findProductsByIds(List.of(alive.getId(), deleted.getId()));

    assertThat(result).hasSize(1);
    ProductInfo info = result.get(0);
    assertThat(info.productId()).isEqualTo(alive.getId());
    assertThat(info.price()).isEqualTo(1500L);
    assertThat(info.quantity()).isEqualTo(7);
    assertThat(info.averageRating()).isNull();
    assertThat(info.imageKey()).isNull();
  }

  @Test
  @DisplayName("장바구니 상품 조회는 상품이 삭제되면 빠진다")
  void getCartItemProductsExcludesDeletedProduct() {
    Product alive = product("alive");
    Sku aliveSku = defaultSku(alive, 1200L, 3);
    Product deleted = product("deleted");
    Sku deletedProductSku = defaultSku(deleted, 1200L, 3);
    entityManager.flush();
    markDeleted(deleted);
    flushAndClear();

    List<SkuInfo> result =
        productQueryRepository.getCartItemProducts(
            List.of(aliveSku.getId(), deletedProductSku.getId()));

    assertThat(result)
        .containsExactly(
            new SkuInfo(
                aliveSku.getId(),
                alive.getId(),
                creatorId,
                prefix + "-alive",
                "기본",
                ProductStatus.ACTIVE,
                1200L,
                3));
  }

  @Test
  @DisplayName("상품 상세 조회는 삭제된 상품이면 비어 있다")
  void findProductDetailByIdExcludesDeleted() {
    Product alive = product("alive");
    defaultSku(alive, 1000L, 1);
    Product deleted = product("deleted");
    defaultSku(deleted, 1000L, 1);
    entityManager.flush();
    markDeleted(deleted);
    flushAndClear();

    assertThat(productQueryRepository.findProductDetailById(alive.getId())).isPresent();
    assertThat(productQueryRepository.findProductDetailById(deleted.getId())).isEmpty();
  }
}
