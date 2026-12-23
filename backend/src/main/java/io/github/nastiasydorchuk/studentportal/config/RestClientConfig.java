package io.github.nastiasydorchuk.studentportal.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.web.client.RestClient;

import java.net.http.HttpClient;
import java.time.Duration;

@Configuration
public class RestClientConfig {
    // The RAG service runs on the same network, so a slow connect means it's down
    private static final Duration CONNECT_TIMEOUT = Duration.ofSeconds(5);
    // A chat answer is two Gemini calls of 10-20 s each on the free tier, so 20-40 s normally.
    // A Gemini retry can push past this; the user then gets "temporarily unavailable" instead of waiting.
    private static final Duration READ_TIMEOUT = Duration.ofSeconds(60);

    @Bean
    public RestClient.Builder restClientBuilder() {
        return RestClient.builder().requestFactory(requestFactory(READ_TIMEOUT));
    }

    // Also used for the token endpoint (RagClientConfig), which needs a shorter read timeout
    public static JdkClientHttpRequestFactory requestFactory(Duration readTimeout) {
        // Force HTTP/1.1: the JDK client otherwise sends an h2c upgrade on plain http://,
        // and uvicorn (the Python RAG service) drops the request body when it sees one.
        HttpClient httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(CONNECT_TIMEOUT)
                .build();
        JdkClientHttpRequestFactory requestFactory = new JdkClientHttpRequestFactory(httpClient);
        requestFactory.setReadTimeout(readTimeout);
        return requestFactory;
    }
}
