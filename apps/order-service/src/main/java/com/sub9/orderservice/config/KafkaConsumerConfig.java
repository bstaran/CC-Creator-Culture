package com.sub9.orderservice.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.support.converter.RecordMessageConverter;
import org.springframework.kafka.support.converter.StringJacksonJsonMessageConverter;
import tools.jackson.databind.json.JsonMapper;

// Boot 자동 구성 리스너 컨테이너 팩토리가 RecordMessageConverter 빈을 자동으로 적용한다.
// 생산자가 JSON 문자열로 발행하므로 리스너 파라미터(이벤트 레코드)로 변환한다.
// 자동 구성 KafkaTemplate에도 설정되지만 send(Message)에서만 쓰인다. Outbox 릴레이는 문자열 send를 써서 영향이 없다.
@Configuration(proxyBeanMethods = false)
public class KafkaConsumerConfig {

    @Bean
    RecordMessageConverter kafkaRecordMessageConverter(JsonMapper jsonMapper) {
        return new StringJacksonJsonMessageConverter(jsonMapper);
    }
}
