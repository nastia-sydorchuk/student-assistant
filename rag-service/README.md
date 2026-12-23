# HW Student Assistant RAG API

A FastAPI service that answers Heriot-Watt University student questions using
retrieval-augmented generation (Gemini + Chroma), grounded in the pages
listed in `sources.json`.

## Setup

```
python -m venv .venv
.venv\Scripts\activate        # or `source .venv/bin/activate` on macOS/Linux
pip install -r requirements.txt
copy .env.example .env        # or `cp` on macOS/Linux
```

Fill in `GOOGLE_API_KEY` in `.env`. `OIDC_ISSUER` and `OIDC_JWKS_URL` are
prefilled for Keycloak started with `docker-compose.dev.yml` (see Development
in the main README). The server refuses to start without the two `OIDC_`
settings; ingestion and evals don't need them.

## Building the knowledge base

A prebuilt vector store is committed in `chroma_db/`, so the server runs
straight after setup. Rebuild it whenever you edit `sources.json`, or to pick
up changes to the university pages (stop the server first):

```
python -m app.ingestion
```

This scrapes every URL in `sources.json`, embeds the pages, and saves them to
`chroma_db/`. It can take a few minutes. If any page fails to load (network
error, 404, empty page), the command lists the failed URLs, exits with an
error, and leaves the existing `chroma_db/` untouched. To build anyway
without the failed pages, add `--allow-partial`.

The new store is built in `chroma_db_tmp/` and only replaces `chroma_db/` once
it's complete, so an interrupted run can't leave a half-built store behind.

## Running

```
uvicorn app.main:app --reload --port 8000
```

The server only loads `chroma_db/`; it never scrapes. If the store is missing
or empty, it refuses to start and tells you to run the ingestion command.

## Tests

```
pip install -r requirements-dev.txt
pytest
```

The tests run offline: Gemini, the retriever, Chroma, and page fetching are
replaced with fakes, so no API key, vector store, or network is needed.

## Evaluation

```
pytest evals
```

Runs the 30 cases in `evals/cases.py` through the real chain (Gemini and
`chroma_db/`), so it needs a real `GOOGLE_API_KEY` and takes about 3 minutes.
`pytest` on its own never collects it. It checks that citations and links
come from the retrieved pages, that answers contain the expected facts, and
that handoffs, declines and wellbeing escalations fire when they should.

The run passes if at least 90% of checks pass (`MIN_PASS_RATE` in
`evals/conftest.py`), since the model isn't fully deterministic. Cases the
chain currently gets wrong have a `known_failure` reason: their checks still
run as expected failures, and show as XPASS once fixed.

To add a case, take the facts from the scraped pages (not from memory of the
site), and keep them short enough to survive rephrasing or translation.

## Endpoints

- `GET /health` — liveness check.
- `POST /rag-query` — ask a question.

  ```json
  {
    "query": "How do I connect to Eduroam?",
    "session_id": "required UUID (e.g. crypto.randomUUID()), reused for every message in a conversation",
    "bot_greeting": "optional greeting to seed a new session's history"
  }
  ```

  Returns `{"answer": ..., "sources": [...]}`. Send the same `session_id` on
  every message of a conversation to keep conversational context; use a new
  one to start a fresh conversation. Requests with a missing or non-UUID
  `session_id` are rejected with 422.

  Length limits (longer values are rejected with 422): `query` 1–1000
  characters after trimming whitespace, `bot_greeting` 500.

  Requests must include an OAuth 2.0 access token, `Authorization: Bearer
  <token>`, which the backend gets from Keycloak with the client credentials
  grant. The service checks that the token:

  - is signed with RS256 by one of the keys published at `OIDC_JWKS_URL`
    (fetched on first use, cached, and fetched again when a token names a new
    key, so key rotation needs no restart);
  - has `iss` equal to `OIDC_ISSUER` and `rag-service` in `aud`;
  - has not expired (30 s allowed for clock differences);
  - has `rag.query` in `scope`.

  Responses follow RFC 6750: 401 with `WWW-Authenticate: Bearer` when no
  token is sent, 401 with `error="invalid_token"` when the token fails a
  check, and 403 with `error="insufficient_scope"` when the scope is missing.
  If the keys can't be fetched, the response is 503: the token may be valid,
  the service just can't check it. Rejection reasons are logged; tokens never
  are.

## Project layout

- `app/config.py` — settings (env vars, model names, paths).
- `app/data.py` — loads `contacts.json` / `sources.json`.
- `app/ingestion.py` — the `python -m app.ingestion` command that scrapes
  `sources.json` and builds the Chroma vector store, plus the loader the
  server uses at startup.
- `app/chains.py` — prompts, retriever, and the conversational RAG chain.
- `app/sessions.py` — in-memory chat history with TTL-based eviction.
- `app/auth.py` — access token checks for `/rag-query`.
- `app/main.py` — the FastAPI app and routes.
- `tests/` — pytest suite, one file per module.
- `evals/` — evaluation set run against real Gemini (`pytest evals`).

## Known limitations

- Chat history is in-process memory (`app/sessions.py`), not shared across
  multiple server instances and lost on restart. Fine for a single-instance
  deployment; move to Redis or similar before scaling horizontally.
- No request rate limiting — put this behind a reverse proxy / API gateway
  that enforces it before exposing the service publicly.
