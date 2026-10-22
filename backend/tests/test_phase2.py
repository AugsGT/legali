"""
Tests for chunking, keyword words and how search results become candidates. No
language model or search model is needed (chunking loads only a tokenizer).
"""

import asyncio
import re

import httpx
import pytest
from openai import InternalServerError

from backend.app import choose, create_chunks, staged
from backend.app.keywords import keywords

sections = staged.load_sections()
LONG = [("BNS", "2"), ("BNS", "303"), ("BNSS", "173"), ("BNSS", "187"), ("BSA", "63")]


@pytest.mark.parametrize("key", LONG)
def test_chunks_fit_the_search_model(key):
    section = sections[key]
    chunks = create_chunks.chunk_section(section["title"], section["text"])
    for chunk in chunks:
        tokens = create_chunks.count_tokens(chunk) + create_chunks.SPECIAL_TOKENS
        assert tokens <= create_chunks.MAX_TOKENS


@pytest.mark.parametrize("key", LONG)
def test_no_words_are_lost(key):
    section = sections[key]
    chunks = create_chunks.chunk_section(section["title"], section["text"])
    kept = set(re.findall(r"\w+", " ".join(chunks)))
    assert set(re.findall(r"\w+", section["text"])) <= kept


def test_references_are_not_split():
    text = "The order made under sub-section (1) of section 5 applies. (2) Next."
    parts = re.split(create_chunks.PARTS, text)
    assert parts[0].endswith("applies.") and parts[1].startswith("(2)")
    assert len(parts) == 2


def test_list_keeps_its_opening_words():
    clauses = " ".join(
        f"({letter}) " + "the device was working properly " * 20 + ";"
        for letter in "abcdef"
    )
    text = f"(1) The conditions are the following, namely:— {clauses}"
    chunks = create_chunks.chunk_section("Conditions.", text)
    assert len(chunks) > 1
    assert all("the following, namely" in chunk for chunk in chunks)


def test_keywords_ignore_case_marks_and_plurals():
    assert keywords("Theft, OFFENCES!") == keywords("theft offence")
    assert keywords("What is the punishment?") == ["punishment"]


def search_results(best_score, numbers):
    def retrieve(question, top_k):
        metas = [{"act": "BNS", "section_number": n} for n in numbers]
        return {"best_score": best_score, "metadatas": [metas]}

    return retrieve


class Examples:
    def search(self, question):
        return [("BNS", n) for n in ("100", "101", "103", "105", "106", "108")]


def test_example_search_cannot_push_out_the_law_search():
    law = ["303", "304", "305", "306", "307", "308", "309", "310", "316", "318"]
    found = choose.find_candidates("q", search_results(0, law), Examples(), sections)
    assert len(found) == choose.CANDIDATES
    kept = {("BNS", n) for n in law[: choose.LAW_PLACES]}
    assert kept <= set(found)


def test_far_off_question_is_refused_without_the_model():
    retrieve = search_results(-8.0, ["303"])
    selection = asyncio.run(
        choose.find_sections(
            None, "m", "a recipe", retrieve, Examples(), sections, min_relevance=-3.0
        )
    )
    assert selection.keys() == []


def test_close_question_passes_the_threshold():
    retrieve = search_results(-1.0, ["303"])
    found = choose.find_candidates("q", retrieve, Examples(), sections, -3.0)
    assert ("BNS", "303") in found


def test_each_part_is_explained_by_its_own_section(monkeypatch):
    """And its summary is about that part, not the whole question."""
    murder, bail = ("BNS", "103"), ("BNSS", "480")
    answers = {"whole": [murder], "part one": [murder], "part two": [bail]}

    async def fake_find_one(client, model, question, *search, whole=None):
        return answers[question]

    async def fake_split(client, model, question):
        return ["part one", "part two"]

    monkeypatch.setattr(choose, "find_one", fake_find_one)
    monkeypatch.setattr(choose, "split_question", fake_split)
    all_sections = {murder: {}, bail: {}}
    selection = asyncio.run(
        choose.find_sections(None, "model", "whole", None, None, all_sections)
    )
    assert selection.found == [(murder, "part one"), (bail, "part two")]
    assert selection.related == []

    # With no section for any part, the whole question's section is explained
    answers.update({"part one": [], "part two": []})
    selection = asyncio.run(
        choose.find_sections(None, "model", "whole", None, None, all_sections)
    )
    assert selection.found == [(murder, "whole")]
    assert selection.unanswered == ["part one", "part two"]


def test_a_part_is_asked_alone_if_the_model_gets_stuck(monkeypatch):
    asked = []

    async def fake_pick(client, model, question, candidates, sections):
        asked.append(question)
        if "longer question" in question:
            request = httpx.Request("POST", "http://model")
            response = httpx.Response(500, request=request)
            raise InternalServerError("stuck", response=response, body=None)
        return ["found"]

    monkeypatch.setattr(choose, "pick", fake_pick)
    monkeypatch.setattr(choose, "find_candidates", lambda *args: ["candidate"])
    found = asyncio.run(
        choose.find_one(None, "m", "part", None, None, {}, whole="whole question")
    )
    assert found == ["found"]
    assert asked[-1] == "part"
