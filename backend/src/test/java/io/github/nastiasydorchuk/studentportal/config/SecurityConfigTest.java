package io.github.nastiasydorchuk.studentportal.config;

import io.github.nastiasydorchuk.studentportal.chat.ChatController;
import io.github.nastiasydorchuk.studentportal.chat.ChatService;
import io.github.nastiasydorchuk.studentportal.chat.api.ChatResponse;
import io.github.nastiasydorchuk.studentportal.common.language.LanguageController;
import io.github.nastiasydorchuk.studentportal.common.language.LanguageResolver;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

// Spring Security is on the classpath only for the RAG service's access tokens; the portal itself
// must stay public. Without SecurityConfig, every request here would get 401 and the POST a 403.
@WebMvcTest(controllers = {LanguageController.class, ChatController.class}, properties = "app.supported-languages=en")
@Import({LanguageResolver.class, SecurityConfig.class})
class SecurityConfigTest {

    @Autowired
    private MockMvc mockMvc;

    @MockitoBean
    private ChatService chatService;

    @Test
    void servesPublicEndpointsWithoutALogin() throws Exception {
        mockMvc.perform(get("/api/languages"))
                .andExpect(status().isOk())
                .andExpect(header().doesNotExist("WWW-Authenticate"));
    }

    @Test
    void acceptsAChatPostWithoutACsrfToken() throws Exception {
        when(chatService.chat(any())).thenReturn(new ChatResponse("Hi!", List.of()));

        mockMvc.perform(post("/api/chat")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"query\": \"hi\", \"session_id\": \"7f3c2a9e-4b1d-4e8a-9c6f-2d5b8e1a0f43\"}"))
                .andExpect(status().isOk());
    }

    @Test
    void answersUnknownPathsWith404RatherThanALoginChallenge() throws Exception {
        mockMvc.perform(get("/api/no-such-endpoint"))
                .andExpect(status().isNotFound());
    }

    @Test
    void createsNoSession() throws Exception {
        mockMvc.perform(get("/api/languages"))
                .andExpect(result -> assertThat(result.getRequest().getSession(false)).isNull())
                .andExpect(header().doesNotExist("Set-Cookie"));
    }

    @Test
    void keepsSpringSecuritysDefaultResponseHeaders() throws Exception {
        mockMvc.perform(get("/api/languages"))
                .andExpect(header().string("X-Content-Type-Options", "nosniff"))
                .andExpect(header().string("X-Frame-Options", "DENY"));
    }
}
