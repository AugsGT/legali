"""
The answer is the statute itself: whole, unchanged, and first. A model's
explanation is off unless it is turned on, and is marked when shown.
"""

import asyncio

from backend.app import choose, rag, staged
from backend.tests.test_bail_table import NoModel
from backend.tests.test_phase1 import FakeModel

sections = staged.load_sections()
LAW_SECTIONS = [key for key in sections if not key[1].startswith("First Schedule")]


def render(model, key, question="q", **options):
    async def collect():
        selection = choose.Selection(found=[(key, question)])
        pieces = choose.stream_answer(
            model, "m", question, selection, sections, **options
        )
        return [piece async for piece in pieces]

    return asyncio.run(collect())


def test_every_section_is_quoted_whole_and_without_the_model():
    assert len(LAW_SECTIONS) == 358 + 531 + 170
    for key in LAW_SECTIONS:
        answer = "".join(render(NoModel(), key))
        law = f"**What the law says:**\n{sections[key]['text']}"
        assert law + choose.NOTICE in answer, key
        assert f"[Section {key[1]}]" in answer.split("**What the law says:**")[0]


def test_explanations_are_off_by_default():
    assert rag.SUMMARY_MODE == "off"


def test_answer_states_its_coverage():
    answer = "".join(render(NoModel(), ("BNS", "303")))
    assert "25 December 2023" in answer
    assert "have not been checked" in answer
    assert "does not mean that it applies to you" in answer
    assert choose.SUMMARY_HEADING not in answer


def test_explanation_comes_after_the_law_and_is_marked():
    sentence = "Whoever commits criminal trespass may be punished."
    model = FakeModel(sentence, {"supported": True})
    answer = "".join(render(model, ("BNS", "329"), summaries=True))
    law_at = answer.index(sections[("BNS", "329")]["text"])
    assert law_at < answer.index(choose.SUMMARY_HEADING) < answer.index(sentence)


def test_law_is_sent_before_the_model_is_asked():
    async def first_pieces():
        selection = choose.Selection(found=[(("BNS", "329"), "q")])
        pieces = choose.stream_answer(
            NoModel(), "m", "q", selection, sections, summaries=True
        )
        # Heading, table lines and law. The next piece would ask the model.
        return [await anext(pieces) for _ in range(3)]

    assert sections[("BNS", "329")]["text"] in "".join(asyncio.run(first_pieces()))


def test_table_comes_before_the_law():
    answer = "".join(render(NoModel(), ("BNS", "303"), "Is theft bailable?"))
    assert answer.index("Bail and arrest") < answer.index("**What the law says:**")
