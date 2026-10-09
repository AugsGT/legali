import asyncio
import logging
import os
import re
import sys
from pathlib import Path
from typing import Annotated, Any, Dict, List, Literal, Optional

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi import Path as PathParameter
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

# Add project root to path
sys.path.append(str(Path(__file__).resolve().parent.parent.parent))

from backend.app.rag import LegalRAG, StartupError
from backend.app.rate_limit import RateLimiter

app = FastAPI(
    title="LEGALI API",
    description="API for Indian Criminal Law RAG System",
    version="1.0.0"
)

# The app's own web page needs no CORS. ALLOWED_ORIGINS in .env lists other
# websites whose pages may call this API, separated by commas.
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in (os.getenv("ALLOWED_ORIGINS") or "").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)

# Questions each address may ask per minute. 0 turns the limit off.
limiter = RateLimiter(int(os.getenv("RATE_LIMIT_PER_MINUTE") or 20))


def within_limit(request: Request):
    address = request.client.host if request.client else "unknown"
    wait = limiter.wait_seconds(address)
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Too many questions. Please wait a little and try again.",
            headers={"Retry-After": str(wait)},
        )


class HideSessionIds(logging.Filter):
    """A session id gives access to a chat, so it is kept out of the request log."""

    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(
                re.sub(r"(/api/sessions/)[^/ ?]+", r"\1<id>", value)
                if isinstance(value, str)
                else value
                for value in record.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(HideSessionIds())

# Initialize RAG System
# We initialize it at module level so it persists across requests
try:
    rag = LegalRAG()
    startup_problem = ""
except StartupError as e:
    # The app still starts, so that /health can say what is wrong
    rag = None
    startup_problem = str(e)
    print(f"\nLEGALI CANNOT ANSWER QUESTIONS: {startup_problem}\n")
except Exception:
    rag = None
    startup_problem = "the search system failed to start (see the server log)"
    logging.getLogger("uvicorn.error").exception("Failed to initialize RAG system")

MAX_QUERY_CHARS = 2000
# Long enough that it cannot be guessed. The web page uses a random UUID.
SESSION_PATTERN = r"^[A-Za-z0-9_-]{16,64}$"

Query = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_QUERY_CHARS
    ),
]
SessionId = Annotated[str, StringConstraints(pattern=SESSION_PATTERN)]


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=100_000)


class QueryRequest(BaseModel):
    query: Query
    # With a session_id, earlier turns come from the saved chat. history is for
    # callers that keep the chat themselves.
    session_id: Optional[SessionId] = None
    history: List[Message] = Field(default_factory=list, max_length=20)

    def earlier_turns(self):
        return [message.model_dump() for message in self.history]


class StreamRequest(QueryRequest):
    session_id: SessionId


class Citation(BaseModel):
    act: str
    section: str
    chapter: str
    text: Optional[str] = None
    id: Optional[str] = None


class QueryResponse(BaseModel):
    answer: str
    citations: List[Citation]
    suggested_questions: List[str] = []
    status: Optional[str] = None  # see status.py
    debug_metadata: Dict[str, Any]


def ready():
    """The search system, or a clear error if it did not start."""
    if not rag:
        raise HTTPException(
            status_code=503,
            detail="The search system did not start. See the server log.",
        )
    return rag


def saved_chats():
    chats = ready().chats
    if not chats:
        raise HTTPException(status_code=503, detail="Chat history is not available")
    return chats


@app.get("/")
def root():
    if not rag:
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "online", "model": "LEGALI v1.0"}


@app.get("/health")
async def health():
    """200 only if a question could be answered now."""
    problems = {}
    if not rag:
        problems["search"] = startup_problem
    else:
        try:
            if await asyncio.to_thread(rag.collection.count) == 0:
                problems["search"] = "the search index is empty"
        except Exception:
            problems["search"] = "the search index cannot be read"
        llm_problem = await rag.llm_problem()
        if llm_problem:
            problems["llm"] = llm_problem
    checks = {name: problems.get(name, "ok") for name in ["search", "llm"]}
    if not rag:
        checks["llm"] = "not checked"
    status = "unavailable" if problems else "ok"
    return JSONResponse(
        {"status": status, "checks": checks}, status_code=503 if problems else 200
    )


@app.get("/api/sessions/{session_id}/messages")
def get_session_messages(
    session_id: Annotated[str, PathParameter(pattern=SESSION_PATTERN)],
):
    return {"messages": saved_chats().messages(session_id)}


@app.delete("/api/sessions/{session_id}")
def delete_session(
    session_id: Annotated[str, PathParameter(pattern=SESSION_PATTERN)],
):
    saved_chats().delete(session_id)
    return {"deleted": True}


@app.post("/query", dependencies=[Depends(within_limit)])
async def query_once(request: QueryRequest):
    """Non streaming version of /chat. Returns the full answer as JSON."""
    result = await ready().aquery(
        request.query, request.earlier_turns(), session_id=request.session_id
    )
    if "error" in result:
        # The language model or the search could not finish the answer
        raise HTTPException(status_code=503, detail=result)
    return result


@app.post("/chat", dependencies=[Depends(within_limit)])
def chat(request: QueryRequest):
    events = ready().stream_search(
        request.query,
        history=request.earlier_turns(),
        session_id=request.session_id,
    )
    return StreamingResponse(events, media_type="text/event-stream")


@app.post("/chat/stream", dependencies=[Depends(within_limit)])
def chat_stream(request: StreamRequest):
    """The same as /chat, but a session_id is required."""
    return chat(request)


# Mount frontend directory to serve static UI
frontend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../frontend"))
app.mount("/", StaticFiles(directory=frontend_path, html=True), name="frontend")

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
