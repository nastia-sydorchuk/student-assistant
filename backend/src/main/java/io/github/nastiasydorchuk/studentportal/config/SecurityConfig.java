package io.github.nastiasydorchuk.studentportal.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;

// The portal has no user accounts: every page and API is public. Spring Security is here only for
// the OAuth 2.0 client that gets access tokens for the RAG service (RagClientConfig). Without this
// chain, Spring Boot's default would put every endpoint, including the health check, behind a login.
@Configuration
public class SecurityConfig {

    @Bean
    public SecurityFilterChain securityFilterChain(HttpSecurity http) {
        http
                .authorizeHttpRequests(requests -> requests.anyRequest().permitAll())
                // CSRF protection guards cookie-based sessions. This API has none (stateless, below), so
                // there is nothing to protect, and leaving it on would reject POST /api/chat.
                .csrf(AbstractHttpConfigurer::disable)
                .sessionManagement(sessions -> sessions.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .formLogin(AbstractHttpConfigurer::disable)
                .httpBasic(AbstractHttpConfigurer::disable)
                .logout(AbstractHttpConfigurer::disable);
        return http.build();
    }
}
