from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document
from langchain_core.messages import AIMessage

from app import main
from app.chains import RagAnswer
from app.config import settings
from app.fake_llm import CANNED_ANSWER, CANNED_SOURCE
from app.main import app, get_chain, get_session_store
from app.sessions import TTLSessionStore


class FakeChain:
    def __init__(self):
        self.calls = []
        self.response = {"result": RagAnswer(outcome="answered", answer="Hello", source_ids=[]), "context": []}
        self.error = None

    async def ainvoke(self, inputs, config):
        self.calls.append((inputs, config))
        if self.error:
            raise self.error
        return self.response


API_KEY = "test-auth-key"
AUTH = {"X-API-Key": API_KEY}


@pytest.fixture(autouse=True)
def auth_key(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_key", API_KEY)


@pytest.fixture
def fake_chain():
    return FakeChain()


@pytest.fixture
def session_store():
    return TTLSessionStore(ttl_seconds=60, max_messages=10)


@pytest.fixture
def client(fake_chain, session_store):
    # Without "with", TestClient skips the lifespan, so no vector store or LLM is loaded.
    # Sends the right key by default; the auth tests override or drop it.
    app.dependency_overrides[get_chain] = lambda: fake_chain
    app.dependency_overrides[get_session_store] = lambda: session_store
    yield TestClient(app, headers=AUTH)
    app.dependency_overrides.clear()


# --- startup -----------------------------------------------------------------


def test_startup_builds_the_chain_from_the_vector_store_and_contacts(monkeypatch):
    built = {}

    def fake_build(vectorstore, contacts, get_session_history):
        built.update(vectorstore=vectorstore, contacts=contacts, get_session_history=get_session_history)
        return "chain"

    monkeypatch.setattr(main, "load_vectorstore", lambda: "store")
    monkeypatch.setattr(main, "load_contacts", lambda: {"it_support": "it@example.ac.uk"})
    monkeypatch.setattr(main, "build_conversational_chain", fake_build)

    with TestClient(app):
        assert app.state.chain == "chain"
        assert built["vectorstore"] == "store"
        assert built["contacts"] == {"it_support": "it@example.ac.uk"}
        assert built["get_session_history"] == app.state.session_store.get


def test_startup_fails_without_a_vector_store(monkeypatch):
    def missing_store():
        raise RuntimeError("No vector store found")

    monkeypatch.setattr(main, "load_vectorstore", missing_store)

    with pytest.raises(RuntimeError, match="No vector store found"):
        with TestClient(app):
            pass


@pytest.mark.parametrize("key", [None, ""])
def test_startup_fails_without_an_auth_key(monkeypatch, key):
    monkeypatch.setattr(settings, "api_auth_key", key)
    monkeypatch.setattr(main, "load_vectorstore", lambda: "store")
    monkeypatch.setattr(main, "build_conversational_chain", lambda *args: "chain")

    with pytest.raises(RuntimeError, match="API_AUTH_KEY is not set"):
        with TestClient(app):
            pass


def test_fake_llm_answers_with_a_source_and_needs_no_vector_store(monkeypatch):
    def fail():
        raise AssertionError("fake LLM mode must not load the vector store")

    monkeypatch.setattr(settings, "fake_llm", True)
    monkeypatch.setattr(main, "load_vectorstore", fail)

    with TestClient(app, headers=AUTH) as client:
        response = client.post("/rag-query", json={"query": "Hi", "session_id": str(uuid4())})

    assert response.status_code == 200
    assert response.json() == {"answer": CANNED_ANSWER, "sources": [CANNED_SOURCE]}


# --- endpoints ---------------------------------------------------------------


def _body(**overrides):
    return {"query": "How do I connect to Eduroam?", "session_id": str(uuid4()), **overrides}


def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_query_returns_answer(client, fake_chain):
    response = client.post("/rag-query", json=_body())

    assert response.status_code == 200
    assert response.json() == {"answer": "Hello", "sources": []}


def test_query_passes_input_and_session_to_chain(client, fake_chain):
    body = _body(query="  Where is the library?  ")

    client.post("/rag-query", json=body)

    inputs, config = fake_chain.calls[0]
    assert inputs == {"input": "Where is the library?"}
    assert config == {"configurable": {"session_id": body["session_id"]}}


def test_sources_map_ids_to_doc_urls_in_model_order_without_duplicates(client, fake_chain):
    fake_chain.response = {
        "result": RagAnswer(outcome="answered", answer="See these", source_ids=[3, 1, 3]),
        "context": [
            Document(page_content="a", metadata={"source": "https://a"}),
            Document(page_content="b", metadata={"source": "https://b"}),
            Document(page_content="c", metadata={"source": "https://c"}),
        ],
    }

    response = client.post("/rag-query", json=_body())

    assert response.json()["sources"] == ["https://c", "https://a"]


def test_sources_ignore_invented_ids_and_docs_without_source(client, fake_chain):
    fake_chain.response = {
        "result": RagAnswer(outcome="answered", answer="See these", source_ids=[0, 1, 2, 5, -1]),
        "context": [
            Document(page_content="a", metadata={"source": "https://a"}),
            Document(page_content="b", metadata={}),
        ],
    }

    response = client.post("/rag-query", json=_body())

    assert response.json()["sources"] == ["https://a"]


def test_same_url_from_different_chunks_is_listed_once(client, fake_chain):
    fake_chain.response = {
        "result": RagAnswer(outcome="answered", answer="See these", source_ids=[1, 2]),
        "context": [
            Document(page_content="a1", metadata={"source": "https://a"}),
            Document(page_content="a2", metadata={"source": "https://a"}),
        ],
    }

    response = client.post("/rag-query", json=_body())

    assert response.json()["sources"] == ["https://a"]


@pytest.mark.parametrize(
    ("outcome", "sources"),
    [("declined", []), ("handed_off", []), ("wellbeing", ["https://a"]), ("answered", ["https://a"])],
)
def test_only_answers_grounded_in_the_context_show_sources(client, fake_chain, outcome, sources):
    fake_chain.response = {
        "result": RagAnswer(outcome=outcome, answer="Reply", source_ids=[1]),
        "context": [Document(page_content="a", metadata={"source": "https://a"})],
    }

    response = client.post("/rag-query", json=_body())

    assert response.json()["sources"] == sources


def test_greeting_seeds_new_session_only(client, session_store):
    body = _body(bot_greeting="Hi! How can I help?")

    client.post("/rag-query", json=body)
    client.post("/rag-query", json=body)

    assert session_store.get(body["session_id"]).messages == [AIMessage(content="Hi! How can I help?")]


def test_no_greeting_leaves_history_empty(client, session_store):
    body = _body()

    client.post("/rag-query", json=body)

    assert session_store.get(body["session_id"]).messages == []


def test_chain_failure_returns_502(client, fake_chain):
    fake_chain.error = RuntimeError("Gemini is down")

    response = client.post("/rag-query", json=_body())

    assert response.status_code == 502
    assert response.json() == {"detail": "Failed to generate an answer. Please try again."}


@pytest.mark.parametrize(
    "overrides",
    [
        {"session_id": "not-a-uuid"},
        {"session_id": None},
        {"query": ""},
        {"query": "   "},
        {"query": "x" * 1001},
        {"bot_greeting": "x" * 501},
    ],
)
def test_invalid_request_is_rejected(client, fake_chain, overrides):
    response = client.post("/rag-query", json=_body(**overrides))

    assert response.status_code == 422
    assert fake_chain.calls == []


def test_missing_session_id_is_rejected(client):
    response = client.post("/rag-query", json={"query": "hi"})

    assert response.status_code == 422


def test_max_length_values_are_accepted(client):
    body = _body(query="x" * 1000, bot_greeting="x" * 500)

    assert client.post("/rag-query", json=body).status_code == 200


# Non-ASCII bytes: the server must reject them, not crash comparing them
@pytest.mark.parametrize("key", ["wrong", "", API_KEY + "x", API_KEY[:-1], "tëst-auth-key".encode("latin-1")])
def test_auth_rejects_wrong_key(client, fake_chain, key):
    response = client.post("/rag-query", json=_body(), headers={"X-API-Key": key})

    assert response.status_code == 401
    assert fake_chain.calls == []


def test_auth_rejects_missing_key(client, fake_chain):
    client.headers.pop("X-API-Key")

    response = client.post("/rag-query", json=_body())

    assert response.status_code == 401
    assert fake_chain.calls == []


@pytest.mark.parametrize("configured", [None, ""])
def test_auth_rejects_everything_when_no_key_is_configured(client, fake_chain, monkeypatch, configured):
    # Fail closed: an unset key must never mean "auth off"
    monkeypatch.setattr(settings, "api_auth_key", configured)

    for headers in ({}, {"X-API-Key": ""}, {"X-API-Key": "anything"}):
        client.headers.pop("X-API-Key", None)
        assert client.post("/rag-query", json=_body(), headers=headers).status_code == 401
    assert fake_chain.calls == []


def test_auth_accepts_correct_key(client):
    response = client.post("/rag-query", json=_body())

    assert response.status_code == 200


def test_health_does_not_require_auth(client):
    client.headers.pop("X-API-Key")

    assert client.get("/health").status_code == 200
