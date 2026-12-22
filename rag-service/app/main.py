import logging
import secrets
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable
from pydantic import BaseModel, StringConstraints

from .chains import RagAnswer, build_conversational_chain, cited_sources
from .config import configure_logging, settings
from .data import load_contacts
from .fake_llm import build_fake_chain
from .ingestion import load_vectorstore
from .sessions import TTLSessionStore

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs once before the server accepts requests; a missing auth key or vector store stops startup here.
    # The key is checked here, not in Settings, because ingestion and evals import settings without serving.
    if not settings.api_auth_key:
        raise RuntimeError("API_AUTH_KEY is not set; the server will not run without authentication")
    session_store = TTLSessionStore(
        ttl_seconds=settings.session_ttl_seconds,
        max_messages=settings.max_history_messages,
    )
    app.state.session_store = session_store
    if settings.fake_llm:
        logger.warning("FAKE_LLM is on: every question gets a canned answer")
        app.state.chain = build_fake_chain()
    else:
        app.state.chain = build_conversational_chain(load_vectorstore(), load_contacts(), session_store.get)
    yield


app = FastAPI(title="HW Student Assistant RAG API", lifespan=lifespan)


def get_chain(request: Request) -> Runnable:
    return request.app.state.chain


def get_session_store(request: Request) -> TTLSessionStore:
    return request.app.state.session_store


def verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = settings.api_auth_key
    # Fails closed: with no key configured, every request is rejected rather than let through.
    # compare_digest takes the same time wherever the strings differ, so timing can't reveal the key.
    if not expected or x_api_key is None or not secrets.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


class QueryRequest(BaseModel):
    # Every request costs several LLM calls, so cap what a client can send.
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    session_id: UUID
    bot_greeting: Annotated[str, StringConstraints(max_length=500)] | None = None


class QueryResponse(BaseModel):
    answer: str
    sources: list[str]


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/rag-query", response_model=QueryResponse, dependencies=[Depends(verify_api_key)])
async def query_rag(
    request: QueryRequest,
    chain: Annotated[Runnable, Depends(get_chain)],
    session_store: Annotated[TTLSessionStore, Depends(get_session_store)],
) -> QueryResponse:
    session_id = str(request.session_id)
    history = session_store.get(session_id)

    if len(history.messages) == 0 and request.bot_greeting:
        history.add_message(AIMessage(content=request.bot_greeting))

    try:
        response = await chain.ainvoke(
            {"input": request.query},
            config={"configurable": {"session_id": session_id}},
        )
    except Exception:
        logger.exception("RAG chain invocation failed for session %s", session_id)
        raise HTTPException(status_code=502, detail="Failed to generate an answer. Please try again.")

    result: RagAnswer = response["result"]
    return QueryResponse(answer=result.answer, sources=cited_sources(result, response["context"]))
