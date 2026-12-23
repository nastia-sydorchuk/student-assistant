[![CI](https://github.com/nastia-sydorchuk/student-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/nastia-sydorchuk/student-assistant/actions/workflows/ci.yml)

# HW Student Assistant

A multilingual onboarding portal for new Heriot-Watt University students, with an AI assistant
that answers questions from official university pages, **cites its sources**, and hands off to
the right support team when it doesn't know.

Built solo: all three services, the ingestion pipeline and the Docker setup.

Independent project, not affiliated with or endorsed by Heriot-Watt University.

![The chat assistant answering a Wi-Fi question and a follow-up about phones, citing its source](docs/chat.gif)

## Use cases

### 1. Browsing the portal in your own language

The whole portal switches language, here from English to French.

![Switching the portal from English to French and browsing the translated pages](docs/fr.gif)

### 2. Asking in your own language

A question asked in Spanish is answered in Spanish.

![A question in Spanish about registering with a GP, answered in Spanish](docs/chat-es.png)

### 3. Knowing when not to answer

From left to right: when the answer isn't in the official pages, the assistant says so and points to
the right team instead of guessing; a student who says they feel lonely is pointed to the wellbeing
team; questions unrelated to university life are politely declined.

<p>
  <img src="docs/handoff.png" width="32%" alt="The assistant saying it can't find how to hire a graduation gown and giving the Student Services email">
  <img src="docs/wellbeing.png" width="32%" alt="The assistant responding to a student who feels lonely and pointing them to the wellbeing team">
  <img src="docs/off-topic.png" width="32%" alt="The assistant declining a question about the football World Cup">
</p>

### 4. Finding your way on campus

The campus map shows a walking route from the student's location to a building.

![The campus map showing a walking route from the student's location to the GRID building](docs/map.png)

## Why

New students, especially international ones, face dozens of scattered university pages in their
first weeks: registration, visas, IT setup, GP registration, induction events. This portal brings
them into one place, in the student's own language (English, Spanish, French, German), with an
assistant that only answers from official sources and says so when it can't.

## Architecture

```mermaid
flowchart LR
  U[Browser] --> F[Angular 21 SSR<br/>frontend]
  F -->|/api| B[Spring Boot 4 API<br/>Java 21]
  B --> M[(MongoDB<br/>content + cached translations)]
  B --> T[Google Cloud Translate]
  B -->|gets access token| K[Keycloak<br/>identity provider]
  B -->|/rag-query + Bearer token| R[FastAPI RAG service]
  R -->|fetches signing keys| K
  R --> C[(Chroma vector store)]
  R --> G[Gemini]
  I[Ingestion CLI] -->|scrapes 44 official pages| C
```

| Service | Stack | Responsibility |
|---|---|---|
| [`frontend/`](frontend/) | Angular 21 (SSR), Bootstrap, ngx-translate, Google Maps | Portal pages, chat widget, language switching, campus map |
| [`backend/`](backend/) | Spring Boot 4, Java 21, Spring Security OAuth2 client, MongoDB, Google Cloud Translate | Content API, on-demand translation with hash-based cache invalidation, chat proxy |
| [`rag-service/`](rag-service/) | FastAPI, LangChain, Chroma, Gemini, all-MiniLM-L6-v2 (ONNX), PyJWT | Retrieval-augmented answers with citations and conversation memory |
| [`keycloak/`](keycloak/) | Keycloak 26, realm declared as JSON | Issues the short-lived access tokens for calls from the backend to the RAG service |

## Engineering decisions

- **Citations you can trust.** The LLM returns structured output (`outcome` + `answer` +
  `source_ids`). The service maps the IDs back to the documents it actually retrieved and drops any
  the model invents, and shows no sources at all when the outcome is a decline or a handoff, so every
  link shown to the student is a page the answer was grounded in.
- **Grounded or handed off.** The assistant answers only from retrieved context. When the answer
  isn't there, it says so and routes the student to the right team's contact. Off-topic questions
  are declined, and messages showing emotional distress are escalated to the wellbeing team first.
- **Retrieval tuned for a small, departmental corpus.** One structured-output call turns each
  question into a standalone English search query and picks a department (IT, wellbeing,
  international, ...) to filter on, so follow-ups such as "what about on my phone?" and questions in
  other languages still find the right pages. The department is an enum built from the contact
  directory, so the model can't invent one. MMR keeps the six chunks from crowding onto one page.
- **Translations cached by content hash.** Content is written once in English. The first request in
  another language translates it and stores the result with a hash of the English source. Editing
  one section re-translates only that section; unchanged content is never re-translated.
- **Safe re-ingestion.** The vector store is rebuilt in a temporary directory and swapped in only
  when complete. Pages that fail to load abort the build (unless `--allow-partial` is passed) instead
  of silently shrinking the knowledge base.
- **Short-lived tokens between services, not a shared secret.** The backend gets a 5-minute access
  token from Keycloak with the OAuth 2.0 client credentials grant and sends it with every chat
  request. The RAG service checks the token's signature against Keycloak's published keys, then
  its issuer, its audience (`rag-service`), its expiry and its scope (`rag.query`). A leaked token
  stops working within minutes and opens nothing else, and the RAG service holds no secret at all.
  All requests share one token, which is renewed a minute before it expires and dropped as soon as
  the RAG service rejects it. New signing keys are picked up without a restart. The client, scope
  and audience are declared in [`keycloak/student-portal-realm.json`](keycloak/student-portal-realm.json)
  and reviewed like code. Moving to another OpenID Connect provider means changing the addresses in
  configuration, plus the scope check where the provider names the claim differently (Okta uses
  `scp`).
- **Failures are visible.** If the RAG service or Keycloak is down, the API returns `503` with a
  standard error body and the chat shows a translated error. It never disguises an outage as an
  answer.
- **Embeddings without PyTorch.** The embedding model runs on ONNX Runtime instead of PyTorch. It cut the Docker images from about 3.9 GB to 2.0 GB.

## Evaluation

I ran a usability study with 8 new international students. Each did the same four onboarding tasks
(Wi-Fi setup, GP registration, wellbeing support, Welcome Week events) on the official university
website and on the portal without the chatbot, in counterbalanced order.

| | Official website | Portal |
|---|---|---|
| Tasks completed | 23/32 (72%) | 32/32 (100%) |
| SUS usability score (0–100) | 38.1 | 96.3 |

The portal was faster and needed fewer clicks on every task. The largest gap was Welcome Week: on
the website only one of eight participants found the event information, while on the portal the
mean time was 22 seconds.

Participants then repeated three of the tasks using the chatbot. All 23 sessions (one participant
skipped a task) ended with a correct answer, with a mean of 1.1 to 2.7 prompts per task. Two answers were accurate but
incomplete: one had no direct contact number and one missed some event dates. With 8
participants, and chatbot tasks repeating ones they had already done on both systems, these results are indicative, not
conclusive.

## Quick start

Needs Docker and a free Gemini API key ([get one here](https://aistudio.google.com/apikey), no billing).

```bash
cp .env.example .env      # paste your Gemini key into GOOGLE_API_KEY, set RAG_CLIENT_SECRET to a long random string
docker compose up --build
```

Open http://localhost:4200. The first build takes a few minutes.

- **Service auth:** the RAG service is not published, and it accepts only requests with a valid
  access token, which the backend gets from Keycloak with the OAuth 2.0 client credentials grant.

- **Content:** MongoDB starts empty and the backend seeds it from
  [`backend/src/main/resources/seed/`](backend/src/main/resources/seed/) on first start.
- **Knowledge base:** the vector store is prebuilt and committed, so nothing is scraped at startup.
- **Languages:** the interface is fully translated. Page content is translated on demand if you add
  a `GOOGLE_TRANSLATE_KEY`; without one, it falls back to English.
- **Map:** the campus map needs a Google Maps key in `frontend/src/environments/environment.ts`
  (see [Development](#development)); without one, everything else works.

## Development

To run the services individually with live reload. Prerequisites: Java 21+, Node 22+, Python 3.12+,
MongoDB, and Docker for Keycloak.

**1. Keycloak**

```bash
cp .env.example .env              # set RAG_CLIENT_SECRET to any long random string; no other key is needed for this step
docker compose -f docker-compose.dev.yml up -d    # http://localhost:8180, ready in about 30 s
```

Starts only Keycloak, published on `127.0.0.1:8180`, with the realm from
[`keycloak/`](keycloak/). Its tokens still name `http://keycloak:8080/...` as their issuer, which
is what the RAG service expects.

**2. RAG service** ([details](rag-service/README.md))

```bash
cd rag-service
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # set GOOGLE_API_KEY (Gemini); the OIDC_ settings already point at Keycloak above
uvicorn app.main:app --port 8000
```

**3. Backend**

```bash
cd backend
RAG_CLIENT_SECRET=<the value from .env> ./mvnw spring-boot:run   # http://localhost:8080
```

Connects to `mongodb://localhost:27017/portal` and seeds any empty collections. Without the right
`RAG_CLIENT_SECRET`, Keycloak refuses the backend and chat requests fail with `503`. Optional env
vars: `MONGODB_URI`, `GOOGLE_TRANSLATE_KEY`, `RAG_SERVICE_URL` (default
`http://localhost:8000/rag-query`), `RAG_TOKEN_URI` (default
`http://localhost:8180/realms/student-portal/protocol/openid-connect/token`), `CORS_ALLOWED_ORIGINS`.

**4. Frontend** ([details](frontend/README.md))

```bash
cd frontend
npm ci
cp src/environments/environment.example.ts src/environments/environment.ts   # optional Maps key
npm start                          # http://localhost:4200, proxies /api to the backend
```

## Tests

333 automated tests: JUnit 127, pytest 107, Vitest 99. The LLM, vector store, Translate API,
Keycloak and network are faked, so every suite runs offline with no API keys.

The auth tests cover both sides of the token flow. On the backend, Spring's real token handling runs
against a mocked token endpoint: one token reused across requests, renewed before expiry, replaced
after a rejection, and a clear `503` when Keycloak refuses the client or is down. In the RAG service,
tokens signed with a test key pair check every rejection: expired, wrong issuer or audience, missing
scope, forged or tampered signature, `alg: none`, and HS256 signed with the public key.

From the repository root:

```bash
(cd backend && ./mvnw test)
(cd rag-service && pip install -r requirements-dev.txt && pytest)
(cd frontend && npm test -- --watch=false && npm run lint)
```

A Playwright test also runs the chat through the real stack, Keycloak included, with `FAKE_LLM=1`
giving a canned answer instead of calling Gemini. `GOOGLE_API_KEY` and `RAG_CLIENT_SECRET` only
have to be set, so any values work:

```bash
docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --build --wait
(cd e2e && npm ci && npx playwright install chromium && npx playwright test)
docker compose down
```

### RAG evaluation

A fixed set of 30 cases runs through the real chain, with Gemini and the committed vector store:
answerable questions (including follow-ups and other languages), questions the pages can't answer,
off-topic questions and messages showing distress. Each answer is checked for:

- **Grounded citations:** every cited source and every link in the answer comes from the retrieved
  pages, and answerable questions cite the page that answers them.
- **Expected facts:** the names, numbers and emails the answer needs.
- **The right behaviour:** handoff to the right contact, declining without contacts, or pointing to
  the wellbeing team.

It runs in CI ([`rag-eval.yml`](.github/workflows/rag-eval.yml)) whenever the RAG service changes
and on demand. The model isn't fully deterministic, so the job passes at a 90% check pass
rate instead of requiring every check. Cases the chain currently gets wrong are recorded as known
failures with their cause ([`evals/cases.py`](rag-service/evals/cases.py)).

```bash
cd rag-service && pytest evals      # needs a real GOOGLE_API_KEY; about 3 minutes
```

## Trade-offs and what I'd change

- **Response time is set by the LLM.** Each question makes two sequential Gemini calls: one to plan
  the search, one to answer. Embedding and search take under a second, so almost all the wait is
  Gemini, and on a free-tier key that varies a lot from minute to minute. Merging the query rewrite
  and the department choice into one call cut a question from three calls to two. On a 7-question
  check, all seven answers stayed the same in substance and five retrieved exactly the same chunks.
  Next step: stream the answer, so the student sees it as it's written.
- **Retrieval misses some answerable questions.** The evaluation set passes 25 of its 30 cases. It
  first passed 21: sending the model six chunks instead of four, with MMR weighted more towards
  relevance, recovered four cases where the answer chunk had been dropped for looking like its
  neighbours. Three of the five left come from the department filter: some pages are tagged with a
  department the routing rules never pick (library hours are `campus_info`, but library questions go
  to `academic_info`), so the right page is filtered out. Next step: fix the page tags or drop the
  filter, and let the eval show which cases recover.
- **Chat history lives in memory.** It is simple and fast, but it limits the RAG service to one
  instance and is lost on restart. Redis would fix both.
- **No rate limiting.** Every question costs two LLM calls, so a public deployment would need a
  per-client limit, at the backend or a gateway.
- **Keycloak runs in development mode.** That means plain HTTP, an embedded database, and the realm
  imported from the repository on start. It adds about 760 MB of memory and 30 s to startup. A
  deployment would use production mode with TLS and Postgres, or a managed identity provider.
- **One shared secret remains.** The backend proves its identity to Keycloak with a client secret,
  which lives in `.env`. Next step: `private_key_jwt`, where the backend signs a short assertion with
  its own private key and Keycloak holds only the public key, so no shared secret exists anywhere.
- **Translation happens on first view.** The first visitor in each language waits for the Translate
  API. Translating whenever the English content changes would remove that wait.
- **The vector store is committed to git.** That makes setup a single command with no scraping, at
  the cost of binary files in the repository. Beyond a demo, it would be built in CI and stored
  outside the repository.
