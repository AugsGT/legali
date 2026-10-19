"""
Tests of the web API. The search system is replaced by a stand-in, so no models
or language model are needed.
"""

import logging
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# api.py imports 'backend.app.rag', so the project root must be on the path
sys.path.append(str(Path(__file__).resolve().parent.parent.parent))

# api.py builds the search system when imported, which is not wanted here
with patch("backend.app.rag.LegalRAG"):
    from backend.app import api

from backend.app.rate_limit import RateLimiter

client = TestClient(api.app)
SESSION = "abcdefgh-12345678"

ANSWER = {
    "answer": "Test answer",
    "citations": [{"act": "BNS", "section": "1", "chapter": "1"}],
    "debug_metadata": {"status": "SUCCESS"},
}


@pytest.fixture
def rag(monkeypatch):
    fake = MagicMock()
    fake.aquery = AsyncMock(return_value=ANSWER)
    fake.llm_problem = AsyncMock(return_value="")
    fake.collection.count.return_value = 5
    fake.stream_search.return_value = iter(['data: {"done": true}\n\n'])
    monkeypatch.setattr(api, "rag", fake)
    # The limit has its own tests
    monkeypatch.setattr(api, "limiter", RateLimiter(0))
    return fake


def test_root_reports_online(rag):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"status": "online", "model": "LEGALI v1.0"}


def test_query_returns_the_answer(rag):
    response = client.post("/query", json={"query": "  test  "})
    assert response.status_code == 200
    assert response.json()["answer"] == "Test answer"
    assert rag.aquery.call_args.args[0] == "test"


def test_query_that_could_not_finish(rag):
    rag.aquery.return_value = {"error": "The language model did not answer."}
    response = client.post("/query", json={"query": "test"})
    assert response.status_code == 503
    assert "language model" in response.json()["detail"]["error"]


def test_chat_passes_the_session_on(rag):
    response = client.post("/chat", json={"query": "test", "session_id": SESSION})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert rag.stream_search.call_args.kwargs["session_id"] == SESSION


@pytest.mark.parametrize(
    "body",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "x" * (api.MAX_QUERY_CHARS + 1)},
        {"query": "test", "session_id": "no spaces allowed"},
        {"query": "test", "session_id": "x" * 65},
        {"query": "test", "session_id": "short"},
        {"query": "test", "history": [{"role": "system", "content": "x"}]},
        {"query": "test", "history": [{"role": "user"}]},
        {"query": "test", "history": [{"role": "user", "content": "x"}] * 21},
    ],
)
@pytest.mark.parametrize("path", ["/chat", "/query"])
def test_bad_requests_are_refused(rag, path, body):
    assert client.post(path, json=body).status_code == 422
    rag.aquery.assert_not_called()
    rag.stream_search.assert_not_called()


def test_chat_stream_needs_a_session(rag):
    assert client.post("/chat/stream", json={"query": "test"}).status_code == 422


def test_health_ok(rag):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["checks"] == {"search": "ok", "llm": "ok"}


def test_health_reports_a_missing_model(rag):
    rag.llm_problem.return_value = "the model 'x' is not available"
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["checks"]["llm"] == "the model 'x' is not available"


def test_health_reports_an_empty_index(rag):
    rag.collection.count.return_value = 0
    assert client.get("/health").status_code == 503


@pytest.mark.parametrize("path", ["/chat", "/query"])
def test_startup_failure_is_reported(rag, monkeypatch, path):
    monkeypatch.setattr(api, "rag", None)
    monkeypatch.setattr(api, "startup_problem", "The search index is missing")
    assert client.post(path, json={"query": "test"}).status_code == 503
    assert client.get("/").status_code == 503
    health = client.get("/health")
    assert health.status_code == 503
    assert health.json()["checks"]["search"] == "The search index is missing"


def test_too_many_questions(rag, monkeypatch):
    monkeypatch.setattr(api, "limiter", RateLimiter(2))
    for _ in range(2):
        assert client.post("/query", json={"query": "test"}).status_code == 200
    response = client.post("/chat", json={"query": "test"})
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0
    rag.stream_search.assert_not_called()


def test_other_websites_are_not_allowed(rag):
    response = client.get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_chats_cannot_be_listed(rag):
    assert client.get("/api/sessions").status_code == 404


def test_saved_chat_can_be_read_and_deleted(rag):
    rag.chats.messages.return_value = [{"role": "user", "content": "q"}]
    path = f"/api/sessions/{SESSION}"
    assert client.get(f"{path}/messages").json()["messages"][0]["content"] == "q"
    assert client.delete(path).status_code == 200
    rag.chats.delete.assert_called_once_with(SESSION)
    assert client.get("/api/sessions/short/messages").status_code == 422


def test_session_ids_are_hidden_from_the_request_log():
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, "%s %s",
        ("GET", f"/api/sessions/{SESSION}/messages"), None,
    )  # fmt: skip
    api.HideSessionIds().filter(record)
    assert record.getMessage() == "GET /api/sessions/<id>/messages"
