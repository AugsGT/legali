"""
Tests for safe ingestion, data files, request limits and the data a fresh copy
of the project needs. No search models or language model are needed.
"""

import json
import logging
import uuid

import chromadb
import pytest

from backend.app import choose, files, staged
from backend.app.rate_limit import RateLimiter
from backend.scripts import ingest

ROOT_DIR = ingest.ROOT_DIR


def chunks(word, count=250):
    return [
        {"id": f"BNS-{i}-1", "act": "BNS", "number": i, "text": f"{word} {i}"}
        for i in range(count)
    ]


def embed(texts):
    return [[1.0, float(i)] for i in range(len(texts))]


@pytest.fixture
def client():
    # A database in memory is shared within the process, so names must differ
    return chromadb.EphemeralClient(), f"test_{uuid.uuid4().hex}"


def stored_texts(client, name):
    return client.get_collection(name).get()["documents"]


def test_index_is_built_and_replaced(client):
    client, name = client
    assert ingest.build_index(client, name, "m", chunks("old"), embed) == 250
    ingest.build_index(client, name, "m", chunks("new", 120), embed)
    assert len(stored_texts(client, name)) == 120
    assert client.get_collection(name).metadata["embedding_model"] == "m"
    names = ingest.collection_names(client)
    assert f"{name}_building" not in names and f"{name}_previous" not in names


@pytest.mark.parametrize("failure", ["embedding", "second batch", "missing chunks"])
def test_failed_build_keeps_the_old_index(client, monkeypatch, failure):
    client, name = client
    ingest.build_index(client, name, "m", chunks("old"), embed)

    def broken_embed(texts):
        raise RuntimeError("out of memory")

    collection_class = type(client.get_collection(name))
    add = collection_class.add

    def broken_add(self, **batch):
        if failure == "second batch" and batch["ids"][0] == "BNS-100-1":
            raise RuntimeError("disk full")
        if failure == "missing chunks" and batch["ids"][0] == "BNS-100-1":
            return None  # a batch that is silently not stored
        return add(self, **batch)

    monkeypatch.setattr(collection_class, "add", broken_add)
    used = broken_embed if failure == "embedding" else embed
    with pytest.raises(RuntimeError):
        ingest.build_index(client, name, "m", chunks("new"), used)

    texts = stored_texts(client, name)
    assert len(texts) == 250 and all(text.startswith("old") for text in texts)
    assert f"{name}_building" not in ingest.collection_names(client)


def test_interrupted_run_is_cleaned_up(client):
    client, name = client
    client.create_collection(f"{name}_building")
    assert ingest.build_index(client, name, "m", chunks("new", 3), embed) == 3


def test_repeated_chunk_ids_are_numbered():
    ids, _, _ = ingest.prepare(chunks("a", 1) + chunks("b", 1))
    assert ids == ["BNS-0-1", "BNS-0-1-dup2"]


def test_failed_write_keeps_the_old_file(tmp_path):
    path = tmp_path / "data.json"
    files.write_json(path, ["old"])
    with pytest.raises(TypeError):
        files.write_json(path, [object()])
    assert json.loads(path.read_text(encoding="utf-8")) == ["old"]
    assert list(tmp_path.iterdir()) == [path]


def test_chunk_file_matches_the_law_text():
    sections = staged.load_sections()
    stored = ingest.load_chunks(ingest.DATA_DIR)
    ids = [chunk["id"] for chunk in stored]
    assert len(ids) == len(set(ids))
    assert {(c["act"], str(c["number"])) for c in stored} == set(sections)


@pytest.mark.parametrize(
    "name",
    [
        "everyday_train.json",
        "plain_questions.json",
        "everyday_val.json",
        "random_questions.json",
        "phase1_questions.json",
        "oos_dev_questions.json",
    ],
)
def test_data_the_app_and_tests_need_is_present(name):
    assert (choose.QUESTION_DIR / name).is_file()


def test_rate_limit():
    now = [0.0]
    limiter = RateLimiter(2, window=60, clock=lambda: now[0])
    assert limiter.wait_seconds("a") == 0
    assert limiter.wait_seconds("a") == 0
    assert limiter.wait_seconds("a") == 61
    assert limiter.wait_seconds("b") == 0
    now[0] = 60
    assert limiter.wait_seconds("a") == 0


def test_rate_limit_can_be_turned_off():
    limiter = RateLimiter(0)
    assert all(limiter.wait_seconds("a") == 0 for _ in range(100))


def test_idle_addresses_are_forgotten(monkeypatch):
    now = [0.0]
    limiter = RateLimiter(5, window=60, clock=lambda: now[0])
    monkeypatch.setattr("backend.app.rate_limit.MAX_ADDRESSES", 3)
    for address in "abc":
        limiter.wait_seconds(address)
    now[0] = 120
    limiter.wait_seconds("d")
    assert list(limiter.requests) == ["d"]


def test_questions_are_not_logged_by_default(tmp_path):
    from test_phase3 import FakeRAG, events

    from backend.app import rag

    records = []
    handler = logging.Handler()
    handler.emit = lambda record: records.append(record.getMessage())
    rag.logger.addHandler(handler)
    try:
        events(FakeRAG(tmp_path), "my private matter", session_id="s" * 16)
    finally:
        rag.logger.removeHandler(handler)
    assert records
    assert not any("private" in message for message in records) or rag.LOG_QUESTIONS
