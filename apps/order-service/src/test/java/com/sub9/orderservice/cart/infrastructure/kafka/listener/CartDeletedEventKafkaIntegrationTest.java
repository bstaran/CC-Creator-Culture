package com.sub9.orderservice.cart.infrastructure.kafka.listener;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.mockito.BDDMockito.then;

import com.sub9.common.identifier.UuidV7Generator;
import com.sub9.common.kafka.event.ProductDeletedEvent;
import com.sub9.common.kafka.event.SkuDeletedEvent;
import com.sub9.common.kafka.topic.KafkaTopics;
import com.sub9.orderservice.cart.application.service.CartCommandService;
import com.sub9.orderservice.support.AbstractIntegrationTest;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import org.apache.kafka.clients.admin.AdminClient;
import org.apache.kafka.clients.admin.AdminClientConfig;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.common.TopicPartition;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.kafka.config.TopicBuilder;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.testcontainers.kafka.KafkaContainer;
import tools.jackson.databind.json.JsonMapper;

@SpringBootTest(properties = {
        // 컨슈머가 토픽 생성 이후 발행된 메시지도 처음부터 읽도록 한다.
        "spring.kafka.consumer.auto-offset-reset=earliest",
        "order.cart-cleanup.enabled=false",
        "management.tracing.export.enabled=false"
})
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
@DisplayName("장바구니 삭제 이벤트 Kafka 수신 통합 테스트")
class CartDeletedEventKafkaIntegrationTest extends AbstractIntegrationTest {

    private static final String CONSUMER_GROUP = "cart-group";
    private static final Instant OCCURRED_AT = Instant.parse("2026-09-27T00:00:00Z");

    // 로컬 Compose와 같은 브로커 이미지를 사용한다.
    private static final KafkaContainer KAFKA = new KafkaContainer("apache/kafka:3.7.2");

    static {
        KAFKA.start();
    }

    @DynamicPropertySource
    static void kafkaProperties(DynamicPropertyRegistry registry) {
        registry.add("spring.kafka.bootstrap-servers", KAFKA::getBootstrapServers);
    }

    @TestConfiguration
    static class KafkaTestConfig {

        @Bean
        NewTopic productDeletedTopic() {
            return TopicBuilder.name(KafkaTopics.PRODUCT_DELETED).partitions(1).replicas(1).build();
        }

        @Bean
        NewTopic skuDeletedTopic() {
            return TopicBuilder.name(KafkaTopics.SKU_DELETED).partitions(1).replicas(1).build();
        }
    }

    // CartCleanupUseCase 구현체(CartCommandService)를 대체한다. CartCleanupAdapter도 이 타입을 주입받는다.
    @MockitoBean
    private CartCommandService cartCleanupUseCase;

    @Autowired
    private KafkaTemplate<String, String> kafkaTemplate;

    @Autowired
    private JsonMapper jsonMapper;

    private final UuidV7Generator uuids = new UuidV7Generator();

    @Test
    @DisplayName("상품 삭제 이벤트를 받으면 해당 상품의 장바구니를 정리하고 오프셋을 커밋한다")
    void productDeletedEventCleansUpCartAndCommitsOffset() {
        UUID productId = uuids.generate();
        String payload = jsonMapper.writeValueAsString(
                new ProductDeletedEvent(uuids.generate(), productId, OCCURRED_AT));

        kafkaTemplate.send(KafkaTopics.PRODUCT_DELETED, payload).join();

        await().atMost(Duration.ofSeconds(20)).untilAsserted(
                () -> then(cartCleanupUseCase).should().cleanupByProductId(productId));
        awaitOffsetCommitted(KafkaTopics.PRODUCT_DELETED);
    }

    @Test
    @DisplayName("SKU 삭제 이벤트를 받으면 해당 SKU의 장바구니를 정리하고 오프셋을 커밋한다")
    void skuDeletedEventCleansUpCartAndCommitsOffset() {
        UUID skuId = uuids.generate();
        String payload = jsonMapper.writeValueAsString(
                new SkuDeletedEvent(uuids.generate(), skuId, OCCURRED_AT));

        kafkaTemplate.send(KafkaTopics.SKU_DELETED, payload).join();

        await().atMost(Duration.ofSeconds(20)).untilAsserted(
                () -> then(cartCleanupUseCase).should().cleanupBySkuId(skuId));
        awaitOffsetCommitted(KafkaTopics.SKU_DELETED);
    }

    private void awaitOffsetCommitted(String topic) {
        TopicPartition partition = new TopicPartition(topic, 0);
        try (AdminClient admin = AdminClient.create(
                Map.of(AdminClientConfig.BOOTSTRAP_SERVERS_CONFIG, KAFKA.getBootstrapServers()))) {
            await().atMost(Duration.ofSeconds(20)).untilAsserted(() -> {
                Map<TopicPartition, OffsetAndMetadata> offsets = admin.listConsumerGroupOffsets(CONSUMER_GROUP)
                        .partitionsToOffsetAndMetadata().get();
                assertThat(offsets).containsKey(partition);
                assertThat(offsets.get(partition).offset()).isEqualTo(1L);
            });
        }
    }
}
