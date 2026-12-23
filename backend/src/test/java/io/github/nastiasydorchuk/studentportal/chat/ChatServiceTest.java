package io.github.nastiasydorchuk.studentportal.chat;

import io.github.nastiasydorchuk.studentportal.chat.api.ChatRequest;
import io.github.nastiasydorchuk.studentportal.chat.api.ChatResponse;
import io.github.nastiasydorchuk.studentportal.common.error.UpstreamUnavailableException;
import io.github.nastiasydorchuk.studentportal.config.AppProperties;
import io.github.nastiasydorchuk.studentportal.config.RagClientConfig;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.oauth2.client.InMemoryOAuth2AuthorizedClientService;
import org.springframework.security.oauth2.client.OAuth2AuthorizedClientManager;
import org.springframework.security.oauth2.client.registration.ClientRegistration;
import org.springframework.security.oauth2.client.registration.InMemoryClientRegistrationRepository;
import org.springframework.security.oauth2.core.AuthorizationGrantType;
import org.springframework.security.oauth2.core.OAuth2AuthorizationException;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.client.ExpectedCount.once;
import static org.springframework.test.web.client.ExpectedCount.twice;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.*;
import static org.springframework.test.web.client.response.MockRestResponseCreators.*;

// The real token handling (Spring's client credentials manager, token cache and RestClient interceptor,
// wired by RagClientConfig as in production), with Keycloak's token endpoint and the RAG service
// replaced by mock servers
class ChatServiceTest {

    private static final String RAG_URL = "http://rag.test/rag-query";
    private static final String TOKEN_URL = "http://keycloak.test/realms/student-portal/protocol/openid-connect/token";
    private static final UUID SESSION_ID = UUID.fromString("7f3c2a9e-4b1d-4e8a-9c6f-2d5b8e1a0f43");
    private static final String CLIENT_BASIC_AUTH = "Basic " + Base64.getEncoder()
            .encodeToString("portal-backend:test-secret".getBytes(StandardCharsets.UTF_8));

    private MockRestServiceServer keycloak;
    private MockRestServiceServer rag;
    private ChatService service;

    @BeforeEach
    void setUp() {
        ClientRegistration registration = ClientRegistration.withRegistrationId(RagClientConfig.REGISTRATION_ID)
                .clientId("portal-backend")
                .clientSecret("test-secret")
                .authorizationGrantType(AuthorizationGrantType.CLIENT_CREDENTIALS)
                .scope("rag.query")
                .tokenUri(TOKEN_URL)
                .build();
        InMemoryClientRegistrationRepository registrations = new InMemoryClientRegistrationRepository(registration);
        InMemoryOAuth2AuthorizedClientService authorizedClients = new InMemoryOAuth2AuthorizedClientService(registrations);

        RestClient.Builder tokenEndpoint = RestClient.builder();
        keycloak = MockRestServiceServer.bindTo(tokenEndpoint).build();
        OAuth2AuthorizedClientManager manager =
                RagClientConfig.authorizedClientManager(registrations, authorizedClients, tokenEndpoint);

        RestClient.Builder ragClient = RestClient.builder();
        rag = MockRestServiceServer.bindTo(ragClient).build();
        service = new ChatService(ragClient, new AppProperties(null, new AppProperties.Rag(RAG_URL), null),
                new RagClientConfig().ragTokenInterceptor(manager, authorizedClients));
    }

    private static ChatRequest request() {
        return new ChatRequest("When is enrolment?", SESSION_ID, "Hi!");
    }

    private static String tokenResponse(String token, int expiresInSeconds) {
        return """
                {"access_token": "%s", "token_type": "Bearer", "expires_in": %d, "scope": "rag.query"}
                """.formatted(token, expiresInSeconds);
    }

    private void keycloakIssues(String token) {
        keycloak.expect(once(), requestTo(TOKEN_URL))
                .andRespond(withSuccess(tokenResponse(token, 300), MediaType.APPLICATION_JSON));
    }

    private void ragAnswersWith(String token) {
        rag.expect(requestTo(RAG_URL))
                .andExpect(header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andRespond(withSuccess("{\"answer\": \"ok\"}", MediaType.APPLICATION_JSON));
    }

    // --- getting and sending the token ---------------------------------------

    @Test
    void asksKeycloakForATokenWithTheClientCredentialsGrant() {
        keycloak.expect(requestTo(TOKEN_URL))
                .andExpect(method(HttpMethod.POST))
                // client_secret_basic: the client id and secret go in the Authorization header
                .andExpect(header(HttpHeaders.AUTHORIZATION, CLIENT_BASIC_AUTH))
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_FORM_URLENCODED))
                .andExpect(content().formDataContains(Map.of("grant_type", "client_credentials", "scope", "rag.query")))
                .andRespond(withSuccess(tokenResponse("token-1", 300), MediaType.APPLICATION_JSON));
        ragAnswersWith("token-1");

        service.chat(request());

        keycloak.verify();
        rag.verify();
    }

    @Test
    void forwardsTheQueryWithTheTokenAndReturnsTheAnswer() {
        keycloakIssues("token-1");
        rag.expect(requestTo(RAG_URL))
                .andExpect(method(HttpMethod.POST))
                .andExpect(header(HttpHeaders.AUTHORIZATION, "Bearer token-1"))
                .andExpect(headerDoesNotExist("X-API-Key"))
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_JSON))
                .andExpect(content().json("""
                        {"query": "When is enrolment?", "session_id": "7f3c2a9e-4b1d-4e8a-9c6f-2d5b8e1a0f43",
                         "bot_greeting": "Hi!"}
                        """, true))
                .andRespond(withSuccess("""
                        {"answer": "In September.", "sources": ["https://hw.ac.uk/enrol"]}
                        """, MediaType.APPLICATION_JSON));

        ChatResponse response = service.chat(request());

        assertThat(response).isEqualTo(new ChatResponse("In September.", List.of("https://hw.ac.uk/enrol")));
        rag.verify();
    }

    @Test
    void reusesTheTokenUntilItNearlyExpires() {
        keycloakIssues("token-1");
        ragAnswersWith("token-1");
        ragAnswersWith("token-1");

        service.chat(request());
        service.chat(request());

        // once(): a second token request would fail the test
        keycloak.verify();
        rag.verify();
    }

    @Test
    void sharesOneTokenWhoeverIsLoggedIn() {
        // The token belongs to the backend. If user login is added later, two students must not each
        // cause a token request: the cache is keyed by principal, so RagClientConfig fixes the principal.
        keycloakIssues("token-1");
        ragAnswersWith("token-1");
        ragAnswersWith("token-1");

        try {
            SecurityContextHolder.getContext().setAuthentication(UsernamePasswordAuthenticationToken.authenticated("alice", null, List.of()));
            service.chat(request());
            SecurityContextHolder.getContext().setAuthentication(UsernamePasswordAuthenticationToken.authenticated("bob", null, List.of()));
            service.chat(request());
        } finally {
            SecurityContextHolder.clearContext();
        }

        keycloak.verify();
    }

    @Test
    void fetchesANewTokenWhenTheCachedOneIsWithinAMinuteOfExpiry() {
        // 30 s left is inside the 60 s clock skew, so the token counts as expired straight away
        keycloak.expect(twice(), requestTo(TOKEN_URL))
                .andRespond(withSuccess(tokenResponse("short-lived", 30), MediaType.APPLICATION_JSON));
        ragAnswersWith("short-lived");
        ragAnswersWith("short-lived");

        service.chat(request());
        service.chat(request());

        keycloak.verify();
    }

    @Test
    void dropsATokenTheRagServiceRejectsAndFetchesANewOne() {
        keycloakIssues("token-1");
        rag.expect(requestTo(RAG_URL))
                .andExpect(header(HttpHeaders.AUTHORIZATION, "Bearer token-1"))
                .andRespond(withStatus(HttpStatus.UNAUTHORIZED)
                        .header(HttpHeaders.WWW_AUTHENTICATE, "Bearer error=\"invalid_token\""));
        keycloakIssues("token-2");
        ragAnswersWith("token-2");

        // The rejected request itself fails; the next one gets a new token instead of resending token-1
        assertThatThrownBy(() -> service.chat(request())).isInstanceOf(UpstreamUnavailableException.class);
        service.chat(request());

        keycloak.verify();
        rag.verify();
    }

    // --- failures --------------------------------------------------------------

    @Test
    void failsWithoutCallingTheRagServiceWhenKeycloakRefusesTheClient() {
        // Keycloak's actual answer to a wrong client secret
        keycloak.expect(requestTo(TOKEN_URL)).andRespond(withStatus(HttpStatus.UNAUTHORIZED)
                .contentType(MediaType.APPLICATION_JSON)
                .body("{\"error\": \"unauthorized_client\", "
                        + "\"error_description\": \"Invalid client or Invalid client credentials\"}"));

        // The rag mock has no expectations, so any request to it would fail the test.
        // Spring parses the OAuth error body only on a 400, so a 401 arrives as invalid_token_response
        // with Keycloak's error in the description, which ChatService logs.
        assertThatThrownBy(() -> service.chat(request()))
                .isInstanceOf(UpstreamUnavailableException.class)
                .hasMessage("The chat assistant is temporarily unavailable.")
                .cause()
                .isInstanceOfSatisfying(OAuth2AuthorizationException.class, e -> {
                    assertThat(e.getError().getErrorCode()).isEqualTo("invalid_token_response");
                    assertThat(e.getError().getDescription()).contains("Invalid client or Invalid client credentials");
                });
        rag.verify();
    }

    @Test
    void failsWithoutCallingTheRagServiceWhenKeycloakIsUnreachable() {
        keycloak.expect(requestTo(TOKEN_URL)).andRespond(withException(new IOException("connection refused")));

        assertThatThrownBy(() -> service.chat(request()))
                .isInstanceOf(UpstreamUnavailableException.class)
                .hasCauseInstanceOf(OAuth2AuthorizationException.class);
        rag.verify();
    }

    @Test
    void throwsWhenTheRagServiceReturnsAnError() {
        keycloakIssues("token-1");
        rag.expect(requestTo(RAG_URL)).andRespond(withStatus(HttpStatus.INTERNAL_SERVER_ERROR).body("boom"));

        assertThatThrownBy(() -> service.chat(request()))
                .isInstanceOf(UpstreamUnavailableException.class)
                .hasMessage("The chat assistant is temporarily unavailable.");
    }

    @Test
    void throwsWhenTheRagServiceRejectsTheRequest() {
        keycloakIssues("token-1");
        rag.expect(requestTo(RAG_URL)).andRespond(withStatus(HttpStatus.UNPROCESSABLE_CONTENT));

        assertThatThrownBy(() -> service.chat(request())).isInstanceOf(UpstreamUnavailableException.class);
    }

    @Test
    void throwsWhenTheRagServiceIsUnreachable() {
        keycloakIssues("token-1");
        rag.expect(requestTo(RAG_URL)).andRespond(withException(new IOException("connection refused")));

        assertThatThrownBy(() -> service.chat(request())).isInstanceOf(UpstreamUnavailableException.class);
    }
}
