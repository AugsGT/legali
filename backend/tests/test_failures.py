"""
A failure must be reported as a failure, never as "the law does not cover this".
A stand-in replaces the language model.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from openai import APIConnectionError, InternalServerError, NotFoundError

from backend.app import choose, rag, references, staged, status
from backend.app.status import UnreadableReply
from backend.tests.test_phase1 import FakeModel, NoExamples, search_nothing_new
from backend.tests.test_phase3 import FakeRAG, events

sections = staged.load_sections()


def find(model, question, search=search_nothing_new, min_relevance=None):
    return asyncio.run(
        choose.find_sections(
            model, "m", question, search, NoExamples(), sections, min_relevance
        )
    )


BAD_REPLIES = [
    "not json",
    "[1]",
    {},
    {"best": None},
    {"best": "the first"},
    {"best": True},
    {"best": 7},  # only two candidates
    {"best": -1, "others": [9]},
]


@pytest.mark.parametrize("reply", BAD_REPLIES)
def test_unusable_choice_is_an_error_not_a_refusal(reply):
    model = FakeModel(reply, reply)
    with pytest.raises(UnreadableReply):
        find(model, "someone took my bag")
    assert len(model.prompts) == 2


def test_second_attempt_is_used():
    model = FakeModel("not json", {"best": 1})
    selection = find(model, "someone took my bag")
    assert selection.keys() == [("BNS", "303")]
    assert selection.status == status.ANSWERED


@pytest.mark.parametrize(
    "reply, expected",
    [
        ({"best": "2"}, [("BNS", "329")]),
        ({"best": 9, "others": [1]}, [("BNS", "303")]),  # as before this change
    ],
)
def test_usable_choices_are_kept(reply, expected):
    assert find(FakeModel(reply), "someone took my bag").keys() == expected


def test_model_choosing_nothing_is_no_match():
    selection = find(FakeModel({"best": 0}), "how do I get a passport")
    assert selection.status == status.NO_MATCH


def test_weak_search_is_no_match_without_the_model():
    def weak(question, top_k):
        return {**search_nothing_new(question, top_k), "best_score": -9}

    selection = find(FakeModel(), "bake a cake", weak, min_relevance=-3)
    assert selection.status == status.NO_MATCH


def test_empty_search_is_a_fault():
    def broken(question, top_k):
        return {"metadatas": [[]], "best_score": float("-inf")}

    with pytest.raises(RuntimeError):
        find(FakeModel(), "someone took my bag", broken, min_relevance=-3)


@pytest.mark.parametrize(
    "question, expected",
    [
        ("What is section 420 of the IPC?", status.OUT_OF_CORPUS),
        ("What is the punishment under the POCSO Act?", status.OUT_OF_CORPUS),
        ("What does section 103 say?", status.NEEDS_CLARIFICATION),
        ("What is section 999 of the BNS?", status.NO_MATCH),
        ("What is section 303 of the BNS?", status.ANSWERED),
        ("Explain sections 303 and 999 of the BNS", status.PARTIAL),
        ("Compare BNS 303, BNS 304, BNS 316 and BNS 318", status.PARTIAL),
    ],
)
def test_status_of_section_lookups(question, expected):
    assert find(FakeModel(), question).status == expected


def test_missing_numbers_are_mentioned():
    keys, _, _, notes = references.check("sections 303 and 999 of the BNS", sections)
    assert keys == [("BNS", "303")] and "999" in notes[0]


def test_part_that_could_not_be_checked_is_not_called_unanswered():
    model = FakeModel(
        {"best": 1},
        {"questions": ["What is theft?", "What is trespass?"]},
        {"best": 1},
        "not json",
        "not json",
    )
    selection = find(model, "What is theft and what is trespass?")
    assert selection.failed == ["What is trespass?"]
    assert selection.unanswered == []
    assert selection.status == status.PARTIAL


def test_all_parts_failing_with_no_other_choice_is_an_error():
    model = FakeModel(
        {"best": 0},
        {"questions": ["a?", "b?"]},
        "x", "x", "x", "x",
    )  # fmt: skip
    with pytest.raises(UnreadableReply):
        find(model, "What is theft and what is trespass?")


def test_unreadable_parts_check_gives_a_partial_answer():
    model = FakeModel({"best": 1}, "x", "x")
    selection = find(model, "What is theft and what is trespass?")
    assert selection.keys() == [("BNS", "303")]
    assert selection.status == status.PARTIAL
    assert choose.PARTS_NOT_CHECKED in selection.notes


def test_staged_mode_does_not_refuse_on_an_unreadable_reply():
    model = FakeModel("not json")
    with pytest.raises(UnreadableReply):
        asyncio.run(
            staged.keep_applicable(model, "m", "q", [], [("BNS", "303")], sections)
        )


REQUEST = httpx.Request("POST", "http://x")


def http_error(kind, code):
    response = httpx.Response(code, request=REQUEST)
    return kind("failed", response=response, body=None)


@pytest.mark.parametrize(
    "failure, expected",
    [
        (APIConnectionError(request=REQUEST), status.MODEL_UNAVAILABLE),
        (http_error(NotFoundError, 404), status.MODEL_UNAVAILABLE),
        (http_error(InternalServerError, 500), status.SYSTEM_ERROR),
        (UnreadableReply("x"), status.SYSTEM_ERROR),
        (RuntimeError("secret detail"), status.SYSTEM_ERROR),
    ],
)
def test_failures_carry_a_status_and_no_refusal(tmp_path, failure, expected):
    system = FakeRAG(tmp_path, fail=failure)
    found = events(system, "What is theft?", session_id="s")
    assert found[-2] == {"status": expected}
    message = found[-1]["error"]
    assert "does not contain information" not in message
    assert "secret detail" not in message
    result = asyncio.run(system.aquery("What is theft?"))
    assert result["status"] == expected
    assert "answer" not in result


def test_real_pipeline_reports_an_unreadable_reply(tmp_path):
    """Through LegalRAG.chosen_events, not a stand-in pipeline."""
    system = FakeRAG(tmp_path)
    system.pipeline = lambda query, client, top_k: rag.LegalRAG.chosen_events(
        system, query, client
    )
    # A high score, so the MIN_RELEVANCE set in .env lets the search through
    system.retrieve = lambda question, top_k: {
        **search_nothing_new(question, top_k),
        "best_score": 10,
    }
    system.examples = NoExamples()
    system.sections = sections
    system.async_client = FakeModel("x", "x")
    found = events(system, "someone took my bag")
    assert found == [
        {"status": status.SYSTEM_ERROR},
        {"error": rag.UNREADABLE_ERROR},
    ]
    system.async_client = FakeModel({"best": 0})
    found = events(system, "someone took my bag")
    assert found[0] == {"chunk": choose.REFUSAL}
    assert found[1]["status"] == status.NO_MATCH


def test_api_response_keeps_the_status():
    # api.py builds the search system when imported, which is not wanted here
    with patch("backend.app.rag.LegalRAG"):
        from backend.app.api import QueryResponse

    reply = QueryResponse(
        answer="a", citations=[], status=status.PARTIAL, debug_metadata={}
    )
    assert reply.model_dump()["status"] == status.PARTIAL


def test_model_with_no_reply_text_is_unreadable():
    async def create(**options):
        message = SimpleNamespace(content=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    with pytest.raises(UnreadableReply):
        asyncio.run(choose.ask_json(client, "m", "p", 10))
