"""
Tests for follow-up questions, saved chats, the answering path and what happens
when something fails. No search models or language model are needed.
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from openai import APIConnectionError

from backend.app import choose, followups, rag, staged
from backend.app.chat_store import ChatStore


def asked(*questions):
    return [{"role": "user", "content": q} for q in questions]


@pytest.mark.parametrize(
    "question",
    [
        "Is it bailable?",
        "and is that a crime?",
        "What is the punishment for it?",
        "Is this offence cognizable?",
        "What about bail?",
        "and the punishment?",
        "Non-bailable?",
        "What is its definition?",
    ],
)
def test_follow_ups_use_the_earlier_question(question):
    resolved, earlier = followups.resolve(question, asked("What is theft?"))
    assert earlier == "What is theft"
    assert resolved == f"What is theft: {question}"


@pytest.mark.parametrize(
    "question",
    [
        "What is the punishment for robbery?",
        "What about robbery?",
        "Someone hit me, is it an offence?",
        "Is it legal to record a phone call?",
        "My neighbour built a wall on my land, what can I do about this",
        "Can police arrest a woman after sunset?",
        "How do I file a complaint?",
    ],
)
def test_other_questions_stand_alone(question):
    assert followups.resolve(question, asked("What is theft?")) == (question, "")


def test_follow_up_of_a_follow_up():
    history = asked("What is theft?", "Is it bailable?")
    _, earlier = followups.resolve("and the punishment?", history)
    assert earlier == "What is theft"


def test_follow_up_without_history():
    assert followups.resolve("Is it bailable?", []) == ("Is it bailable?", "")


def test_saved_chats_are_kept_apart(tmp_path):
    store = ChatStore(tmp_path / "chat.db")
    store.save_exchange("a", "first", "one")
    store.save_exchange("b", "other", "two")
    store.save_exchange("a", "second", "three")
    assert [m["content"] for m in store.messages("a")] == [
        "first", "one", "second", "three"
    ]  # fmt: skip
    store.delete("a")
    assert store.messages("a") == []
    assert len(store.messages("b")) == 2


def test_saving_at_the_same_time(tmp_path):
    store = ChatStore(tmp_path / "chat.db")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: store.save_exchange("s", f"q{i}", "a"), range(40)))
    messages = store.messages("s")
    assert len(messages) == 80
    # Each question is directly followed by its answer
    assert [m["role"] for m in messages] == ["user", "assistant"] * 40


class FakeRAG(rag.LegalRAG):
    """LegalRAG without the models. The pipeline just repeats the question."""

    def __init__(self, folder, fail=None):
        self.chats = ChatStore(folder / "chat.db")
        self.async_client = None
        self.fail = fail
        self.seen = []

    async def pipeline(self, query, client, top_k):
        self.seen.append(query)
        yield {"chunk": f"answer to {query}"}
        if self.fail:
            raise self.fail
        yield {"citations": [], "chips": []}


def events(system, question, **options):
    async def collect():
        return [e async for e in system.answer_events(question, **options)]

    return asyncio.run(collect())


def test_complete_answer_ends_with_done_and_is_saved(tmp_path):
    system = FakeRAG(tmp_path)
    found = events(system, "What is theft?", session_id="s")
    assert found[-1] == {"done": True}
    assert system.chats.messages("s")[1]["content"] == "answer to What is theft?"


def test_follow_up_comes_from_the_saved_chat(tmp_path):
    system = FakeRAG(tmp_path)
    events(system, "What is theft?", session_id="s")
    found = events(system, "Is it bailable?", session_id="s")
    assert system.seen[-1] == "What is theft: Is it bailable?"
    assert "follow-up" in found[0]["chunk"]
    # The chat keeps what the person typed
    assert system.chats.messages("s")[2]["content"] == "Is it bailable?"


def test_another_session_does_not_share_history(tmp_path):
    system = FakeRAG(tmp_path)
    events(system, "What is theft?", session_id="s")
    events(system, "Is it bailable?", session_id="t")
    assert system.seen[-1] == "Is it bailable?"


@pytest.mark.parametrize(
    "failure, message",
    [
        (APIConnectionError(request=httpx.Request("POST", "http://x")), rag.LLM_ERROR),
        (ValueError("secret detail"), rag.SEARCH_ERROR),
    ],
)
def test_failed_answer_is_reported_and_not_saved(tmp_path, failure, message):
    system = FakeRAG(tmp_path, fail=failure)
    found = events(system, "What is theft?", session_id="s")
    assert found[-1] == {"error": message}
    assert {"done": True} not in found
    assert system.chats.messages("s") == []


def test_query_gives_the_same_answer_as_the_stream(tmp_path):
    system = FakeRAG(tmp_path)

    async def streamed():
        lines = [line async for line in system.stream_search("What is theft?")]
        return [json.loads(line.removeprefix("data: ")) for line in lines]

    text = "".join(e.get("chunk", "") for e in asyncio.run(streamed()))
    result = asyncio.run(system.aquery("What is theft?"))
    assert result["answer"] == text
    assert result["debug_metadata"]["mode"] == rag.ANSWER_MODE
    assert result["debug_metadata"]["model"] == rag.ANSWER_MODEL


def test_law_is_quoted_when_the_model_stops_answering():
    class Completions:
        async def create(self, **options):
            raise APIConnectionError(request=httpx.Request("POST", "http://x"))

    client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    sections = staged.load_sections()

    async def collect():
        selection = choose.Selection(found=[(("BNS", "303"), "What is theft?")])
        pieces = choose.stream_answer(
            client, "m", "What is theft?", selection, sections, summaries=True
        )
        return "".join([piece async for piece in pieces])

    text = asyncio.run(collect())
    assert choose.NO_SUMMARY in text
    assert sections[("BNS", "303")]["text"] in text


class FakeChroma:
    def __init__(self, count=0, built_with=None, exists=True):
        metadata = {"embedding_model": built_with} if built_with else {}
        self.collection = SimpleNamespace(count=lambda: count, metadata=metadata)
        self.names = [rag.COLLECTION_NAME] if exists else []

    def list_collections(self):
        return [SimpleNamespace(name=name) for name in self.names]

    def get_collection(self, name):
        return self.collection


@pytest.mark.parametrize(
    "chroma, words",
    [
        (FakeChroma(exists=False), "does not exist"),
        (FakeChroma(count=0), "is empty"),
        (FakeChroma(count=3, built_with="another/model"), "was built with"),
    ],
)
def test_startup_says_what_is_wrong_with_the_index(chroma, words):
    with pytest.raises(rag.StartupError, match=words):
        rag.open_collection(chroma)


def test_index_without_a_recorded_model_is_accepted():
    assert rag.open_collection(FakeChroma(count=3)).count() == 3


def test_missing_trained_model_folder():
    with pytest.raises(rag.StartupError, match="does not exist"):
        rag.check_model_folder("training/outputs/no_such_model")
    rag.check_model_folder("BAAI/bge-base-en-v1.5")


@pytest.mark.parametrize(
    "listed, problem",
    [([rag.ANSWER_MODEL + ":latest"], ""), (["other"], "is not available")],
)
def test_language_model_check(tmp_path, monkeypatch, listed, problem):
    monkeypatch.setattr(rag, "USE_OPENROUTER", False)

    async def list_models():
        return SimpleNamespace(data=[SimpleNamespace(id=name) for name in listed])

    quick = SimpleNamespace(models=SimpleNamespace(list=list_models))
    system = FakeRAG(tmp_path)
    system.async_client = SimpleNamespace(with_options=lambda **options: quick)
    assert problem in asyncio.run(system.llm_problem())
    assert bool(problem) == bool(asyncio.run(system.llm_problem()))


@pytest.mark.parametrize("key", ["", "sk-or-your_api_key_here"])
def test_openrouter_without_a_real_key_is_reported(tmp_path, monkeypatch, key):
    monkeypatch.setattr(rag, "USE_OPENROUTER", True)
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    problem = asyncio.run(FakeRAG(tmp_path).llm_problem())
    assert "OPENROUTER_API_KEY" in problem


@pytest.mark.parametrize(
    "question, expected",
    [
        ("What is the punishment for theft?", [("BNS", "303")]),
        ("What kinds of punishment are there?", [("BNS", "4"), ("BNS", "303")]),
    ],
)
def test_general_punishment_list_is_only_chosen_when_asked_about(question, expected):
    async def create(**options):
        message = SimpleNamespace(content='{"best": 1, "others": [2]}')
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    candidates = [("BNS", "4"), ("BNS", "303")]
    picked = choose.pick(client, "m", question, candidates, staged.load_sections())
    assert asyncio.run(picked) == expected
