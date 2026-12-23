package io.github.nastiasydorchuk.studentportal.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.converter.FormHttpMessageConverter;
import org.springframework.security.authentication.AnonymousAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.authority.AuthorityUtils;
import org.springframework.security.oauth2.client.AuthorizedClientServiceOAuth2AuthorizedClientManager;
import org.springframework.security.oauth2.client.ClientCredentialsOAuth2AuthorizedClientProvider;
import org.springframework.security.oauth2.client.OAuth2AuthorizedClientManager;
import org.springframework.security.oauth2.client.OAuth2AuthorizedClientService;
import org.springframework.security.oauth2.client.endpoint.RestClientClientCredentialsTokenResponseClient;
import org.springframework.security.oauth2.client.http.OAuth2ErrorResponseErrorHandler;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.security.oauth2.client.web.client.OAuth2ClientHttpRequestInterceptor;
import org.springframework.security.oauth2.core.http.converter.OAuth2AccessTokenResponseHttpMessageConverter;
import org.springframework.web.client.RestClient;

import java.time.Duration;

// Gets access tokens for the RAG service with the OAuth 2.0 client credentials grant: the backend
// authenticates to Keycloak as the client "portal-backend" and receives a short-lived token, which
// ChatService sends as "Authorization: Bearer ...". The registration itself (client id, secret,
// scope, token endpoint) is in application.properties under spring.security.oauth2.client.
@Configuration
public class RagClientConfig {

    // spring.security.oauth2.client.registration.<this id>
    public static final String REGISTRATION_ID = "rag";

    // Keycloak answers in milliseconds; if it hangs, the student shouldn't wait on it
    private static final Duration TOKEN_READ_TIMEOUT = Duration.ofSeconds(10);

    // The token belongs to the backend, not to whoever made the request. Cached tokens are stored per
    // principal, so a fixed one means one shared token, even if user login is added later.
    private static final Authentication SERVICE_PRINCIPAL = new AnonymousAuthenticationToken(
            "rag-client", "portal-backend", AuthorityUtils.createAuthorityList("ROLE_ANONYMOUS"));

    // Not request-bound like Spring's default manager: the token is cached in the authorized client
    // service and shared by all requests, rather than stored in each visitor's HTTP session.
    @Bean
    public OAuth2AuthorizedClientManager ragAuthorizedClientManager(
            ClientRegistrationRepository registrations, OAuth2AuthorizedClientService authorizedClients) {
        RestClient.Builder tokenEndpoint = RestClient.builder()
                .requestFactory(RestClientConfig.requestFactory(TOKEN_READ_TIMEOUT));
        return authorizedClientManager(registrations, authorizedClients, tokenEndpoint);
    }

    // Separate from the bean so tests can point the token endpoint at a mock server
    public static OAuth2AuthorizedClientManager authorizedClientManager(
            ClientRegistrationRepository registrations, OAuth2AuthorizedClientService authorizedClients,
            RestClient.Builder tokenEndpoint) {
        // Same converters and error handler as Spring's default token client, which has no timeouts
        RestClientClientCredentialsTokenResponseClient tokenClient = new RestClientClientCredentialsTokenResponseClient();
        tokenClient.setRestClient(tokenEndpoint
                .configureMessageConverters(converters -> {
                    converters.addCustomConverter(new FormHttpMessageConverter());
                    converters.addCustomConverter(new OAuth2AccessTokenResponseHttpMessageConverter());
                })
                .defaultStatusHandler(new OAuth2ErrorResponseErrorHandler())
                .build());

        // Reuses the cached token until it is within 60 s of expiry (the provider's default clock skew),
        // then fetches a new one
        ClientCredentialsOAuth2AuthorizedClientProvider provider = new ClientCredentialsOAuth2AuthorizedClientProvider();
        provider.setAccessTokenResponseClient(tokenClient);

        AuthorizedClientServiceOAuth2AuthorizedClientManager manager =
                new AuthorizedClientServiceOAuth2AuthorizedClientManager(registrations, authorizedClients);
        manager.setAuthorizedClientProvider(provider);
        return manager;
    }

    @Bean
    public OAuth2ClientHttpRequestInterceptor ragTokenInterceptor(
            OAuth2AuthorizedClientManager ragAuthorizedClientManager, OAuth2AuthorizedClientService authorizedClients) {
        OAuth2ClientHttpRequestInterceptor interceptor = new OAuth2ClientHttpRequestInterceptor(ragAuthorizedClientManager);
        interceptor.setClientRegistrationIdResolver(request -> REGISTRATION_ID);
        interceptor.setPrincipalResolver(request -> SERVICE_PRINCIPAL);
        // When the RAG service answers 401 with error="invalid_token" (for example after a Keycloak key
        // rotation), drop the cached token so the next request fetches a new one. Spring's default
        // keeps sending the rejected token until it expires.
        interceptor.setAuthorizationFailureHandler(
                OAuth2ClientHttpRequestInterceptor.authorizationFailureHandler(authorizedClients));
        return interceptor;
    }
}
