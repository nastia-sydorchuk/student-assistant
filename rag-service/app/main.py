import logging
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable
from pydantic import BaseModel, StringConstraints

from .auth import verify_token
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
    # Runs once before the server accepts requests; missing auth settings or vector store stop startup here.
    # Auth is checked here, not in Settings, because ingestion and evals import settings without serving.
    missing = [name for name in ("oidc_issuer", "oidc_jwks_url") if not getattr(settings, name)]
    if missing:
        names = ", ".join(name.upper() for name in missing)
        raise RuntimeError(f"{names} not set; the server will not run without authentication")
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


@app.post("/rag-query", response_model=QueryResponse, dependencies=[Depends(verify_token)])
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
