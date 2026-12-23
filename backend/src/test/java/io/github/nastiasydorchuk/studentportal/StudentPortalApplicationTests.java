package io.github.nastiasydorchuk.studentportal;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.test.web.servlet.MockMvc;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

// Dummy values stand in for the env vars; neither Mongo, Translate nor Keycloak connects at startup
// (seeding is off because it would query Mongo)
@SpringBootTest(properties = {
		"spring.mongodb.uri=mongodb://localhost:27017/test",
		"google.translate.api-key=test-key",
		"app.seed.enabled=false"
})
@AutoConfigureMockMvc
class StudentPortalApplicationTests {

	@Autowired
	private MockMvc mockMvc;

	@Test
	void contextLoads() {
	}

	// Docker's health check calls this; Spring Security must not put it behind a login
	@Test
	void healthCheckNeedsNoLogin() throws Exception {
		mockMvc.perform(get("/actuator/health")).andExpect(status().isOk());
	}

}
