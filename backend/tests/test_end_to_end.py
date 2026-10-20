"""
Search and complete answers with the real index and models. These are skipped
when the index, the search models or the language model are not available.

They check that the parts work together on a few clear questions. They do not
measure how good the answers are (training/evaluate_app.py does, in part).
"""

import asyncio

import pytest

from backend.app import choose, rag


@pytest.fixture(scope="module")
def system():
    try:
        return rag.LegalRAG()
    except Exception as e:  # no index or no models, for example in CI
        pytest.skip(f"search system not available: {e}")


@pytest.mark.parametrize(
    "question, section",
    [
        ("What is the punishment for murder?", "103"),
        ("Someone stole my phone", "303"),
        ("A man cheated me out of my money", "318"),
    ],
)
def test_search_finds_the_section(system, question, section):
    found = system.retrieve(question, top_k=30)
    assert section in [str(m["section_number"]) for m in found["metadatas"][0]]


def test_candidates_include_the_section(system):
    if rag.ANSWER_MODE != "choose":
        pytest.skip("only used in the choose mode")
    found = choose.find_candidates(
        "What is the punishment for murder?",
        system.retrieve,
        system.examples,
        system.sections,
    )
    assert ("BNS", "103") in found


@pytest.fixture(scope="module")
def answering(system):
    async def check():
        async with rag.new_client() as client:
            system.async_client = client
            return await system.llm_problem()

    problem = asyncio.run(check())
    if problem:
        pytest.skip(problem)
    return system


def test_named_section_is_quoted(answering):
    result = answering.query("What is section 303 of BNS?")
    assert result["debug_metadata"]["status"] == "SUCCESS"
    if rag.ANSWER_MODE == "choose":
        assert result["citations"][0]["id"] == "BNS-303"
        assert answering.sections[("BNS", "303")]["text"] in result["answer"]


def test_plain_question_is_answered(answering):
    result = answering.query("What is the punishment for murder?")
    assert "103" in " ".join(c["id"] + c["section"] for c in result["citations"])


@pytest.mark.parametrize(
    "question, section",
    [
        ("What is the punishment for theft?", "BNS-303"),
        ("What is the punishment for cheating?", "BNS-318"),
    ],
)
def test_plain_punishment_question_gives_the_basic_offence(
    answering, question, section
):
    assert answering.query(question)["citations"][0]["id"] == section


def test_question_outside_the_law_is_refused(answering):
    result = answering.query("How do I bake a pineapple cake?")
    assert "does not contain information" in result["answer"]
    assert result["citations"] == []
