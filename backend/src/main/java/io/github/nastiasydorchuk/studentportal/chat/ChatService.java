package io.github.nastiasydorchuk.studentportal.chat;

import io.github.nastiasydorchuk.studentportal.chat.api.ChatRequest;
import io.github.nastiasydorchuk.studentportal.chat.api.ChatResponse;
import io.github.nastiasydorchuk.studentportal.common.error.UpstreamUnavailableException;
import io.github.nastiasydorchuk.studentportal.config.AppProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.http.client.ClientHttpRequestInterceptor;
import org.springframework.security.oauth2.core.OAuth2AuthorizationException;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

@Service
public class ChatService {
    private static final Logger logger = LoggerFactory.getLogger(ChatService.class);
    private static final String UNAVAILABLE_MESSAGE = "The chat assistant is temporarily unavailable.";

    private final RestClient restClient;

    // ragTokenInterceptor (RagClientConfig) adds "Authorization: Bearer <access token>" to every request
    public ChatService(RestClient.Builder restClientBuilder, AppProperties properties,
                       ClientHttpRequestInterceptor ragTokenInterceptor) {
        // Clone: the builder is a shared bean, and the RAG token must not leak into other clients
        this.restClient = restClientBuilder.clone()
                .baseUrl(properties.rag().url())
                .requestInterceptor(ragTokenInterceptor)
                .build();
    }

    public ChatResponse chat(ChatRequest request) {
        try {
            return restClient.post()
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(ChatResponse.class);
        } catch (RestClientResponseException e) {
            logger.debug("RAG service response body: {}", e.getResponseBodyAsString());
            throw new UpstreamUnavailableException(UNAVAILABLE_MESSAGE, e);
        } catch (RestClientException e) {
            throw new UpstreamUnavailableException(UNAVAILABLE_MESSAGE, e);
        } catch (OAuth2AuthorizationException e) {
            // No token, so no request to the RAG service: Keycloak is unreachable, or it refused the
            // client (usually RAG_CLIENT_SECRET not matching the realm's). Spring reports a 401 from
            // Keycloak as invalid_token_response, with Keycloak's own error in the description, so log
            // both. Neither contains the secret or a token.
            logger.warn("Could not get an access token for the RAG service: {}", e.getError());
            throw new UpstreamUnavailableException(UNAVAILABLE_MESSAGE, e);
        }
    }
}
