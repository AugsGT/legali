"""
Tests for section lookup, summary checking and the choosing steps. A stand-in
replaces the language model, so these test the code, not the model's judgement.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from backend.app import choose, references, staged, verify

sections = staged.load_sections()


class FakeModel:
    """Gives the listed replies in order and remembers the prompts."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []
        self.chat = SimpleNamespace(completions=self)

    async def create(self, messages, **options):
        self.prompts.append(messages[0]["content"])
        reply = self.replies.pop(0)
        if not isinstance(reply, str):
            reply = json.dumps(reply)
        message = SimpleNamespace(content=reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def run(coroutine):
    return asyncio.run(coroutine)


def collect(pieces):
    async def join():
        return "".join([piece async for piece in pieces])

    return run(join())


# --- section numbers ---


@pytest.mark.parametrize(
    "question, expected",
    [
        ("What is section 103 of the BNS?", [("BNS", "103")]),
        ("sec 482 of BNSS", [("BNSS", "482")]),
        ("u/s 351 BNS what is the punishment", [("BNS", "351")]),
        ("tell me about s. 318 BNS", [("BNS", "318")]),
        ("BNSS 144", [("BNSS", "144")]),
        ("What is BSA section 23?", [("BSA", "23")]),
        ("Which section of BNS 2023 is section 85?", [("BNS", "85")]),
        ("Explain Section 303(2) of the BNS", [("BNS", "303")]),
        ("Compare BNS 316 and BNS 318", [("BNS", "316"), ("BNS", "318")]),
        ("sections 303 and 304 of the BNS", [("BNS", "303"), ("BNS", "304")]),
        (
            "Section 164 of the Bharatiya Nagarik Suraksha Sanhita",
            [("BNSS", "164")],
        ),
        (
            "Can I file under Section 329 BNS and is it a criminal act?",
            [("BNS", "329")],
        ),
    ],
)
def test_named_sections_are_found(question, expected):
    assert references.look_up(question, sections) == (expected, "")


@pytest.mark.parametrize(
    "question",
    [
        "What is section 420 of the IPC?",
        "Explain section 438 CrPC",
        "What does section 65B of the Indian Evidence Act say?",
        "What is section 138 of the Negotiable Instruments Act?",
        "Section 66 of the Information Technology Act",
        "What is section 999 of the BNS?",
        "Explain section 600 BNSS",
    ],
)
def test_other_laws_and_missing_numbers_are_refused(question):
    keys, message = references.look_up(question, sections)
    assert keys == [] and message


@pytest.mark.parametrize(
    "question",
    [
        "Can my builder delay possession of my flat under RERA?",
        "What is the punishment under the POCSO Act?",
        "What does the Motor Vehicles Act say about helmets?",
    ],
)
def test_outside_law_without_a_number_is_refused(question):
    keys, message = references.look_up(question, sections)
    assert keys == [] and "not in this app" in message


def test_number_without_a_law_asks_which_one():
    keys, message = references.look_up("What does section 103 say?", sections)
    assert keys == []
    assert "Bharatiya Nyaya Sanhita" in message
    assert "Bharatiya Nagarik Suraksha Sanhita" in message


@pytest.mark.parametrize(
    "question",
    [
        "What is the punishment for theft?",
        "The police held him for 24 hours",
        "He took 5 cents of my land in 2023",
        "Is it a criminal act to follow someone?",
    ],
)
def test_ordinary_numbers_are_not_sections(question):
    assert references.look_up(question, sections) == ([], "")


# --- summary checking ---

LAW = (
    "Whoever commits criminal trespass shall be punished with imprisonment for a "
    "term which may extend to three months, or with fine which may extend to five "
    "thousand rupees, or with both."
)


def test_number_words_are_read():
    assert verify.to_digits("five thousand rupees") == "5000 rupees"
    assert verify.to_digits("twenty-four hours") == "24 hours"


@pytest.mark.parametrize(
    "sentence",
    [
        "The person may be jailed for up to 3 months.",
        "The fine may be up to 5,000 rupees.",
    ],
)
def test_rules_accept_amounts_from_the_law(sentence):
    assert verify.rule_problem(sentence, LAW) == ""


@pytest.mark.parametrize(
    "sentence",
    [
        "The person may be jailed for up to six months.",
        "The fine may be up to 50,000 rupees.",
        "The punishment can be death.",
        "This is a non-bailable offence.",
        "The court may order compensation.",
        "You should complain to the police.",
        "The police may punish the person.",
        "This situation counts as trespass.",
    ],
)
def test_rules_reject_what_the_law_does_not_say(sentence):
    assert verify.rule_problem(sentence, LAW)


def test_summary_is_dropped_when_most_of_it_fails():
    # The second sentence fails the rules, so only the first reaches the model
    model = FakeModel({"supported": False})
    text, removed = run(
        verify.check_summary(
            model, "m", "Report it at once. It carries death.", "Trespass", LAW
        )
    )
    assert text == "" and len(removed) == 2


def test_unsupported_sentence_is_removed():
    summary = (
        "The fine may be 5000 rupees. The jail term may be three months. "
        "A report must be made first."
    )
    model = FakeModel({"supported": True}, {"supported": True}, {"supported": False})
    text, removed = run(verify.check_summary(model, "m", summary, "Trespass", LAW))
    assert "report" not in text and "5000" in text
    assert len(removed) == 1


def test_unreadable_check_shows_no_summary():
    model = FakeModel("not json")
    text, _ = run(
        verify.check_summary(model, "m", "The fine may be 5000 rupees.", "T", LAW)
    )
    assert text == ""


# --- choosing and answering ---


def search_nothing_new(question, top_k):
    metas = [{"act": "BNS", "section_number": n} for n in ("303", "329")]
    return {"metadatas": [metas]}


class NoExamples:
    def search(self, question):
        return []


def find(model, question):
    return run(
        choose.find_sections(
            model, "m", question, search_nothing_new, NoExamples(), sections
        )
    )


def test_candidates_show_title_and_text():
    model = FakeModel({"best": 1, "others": []})
    find(model, "someone took my bag")
    assert "1. Theft." in model.prompts[0]
    assert sections[("BNS", "303")]["text"][:100] in model.prompts[0]


def test_named_section_needs_no_model():
    selection = find(FakeModel(), "What is section 103 of the BNS?")
    assert selection.keys() == [("BNS", "103")]


def test_refusal_gives_empty_selection():
    selection = find(FakeModel({"best": 0}), "how do I get a passport")
    assert selection.keys() == []
    answer = collect(
        choose.stream_answer(FakeModel(), "m", "q", selection, sections)
    )
    assert "does not contain information" in answer


def test_each_part_gets_its_own_section():
    model = FakeModel(
        {"best": 1},
        {"questions": ["What is theft?", "What is trespass?"]},
        {"best": 1},
        {"best": 2},
    )
    selection = find(model, "What is theft and what is trespass?")
    assert [key for key, _ in selection.found] == [("BNS", "303"), ("BNS", "329")]


def test_part_without_a_section_is_reported():
    model = FakeModel(
        {"best": 1},
        {"questions": ["What is theft?", "How do I renew a visa?"]},
        {"best": 1},
        {"best": 0},
    )
    selection = find(model, "What is theft and how do I renew a visa?")
    assert selection.unanswered == ["How do I renew a visa?"]


@pytest.mark.parametrize(
    "act", ["non-bailable offence", "the offence", "a cognizable case", "none"]
)
def test_general_words_do_not_count_as_an_act(act):
    model = FakeModel({"act": act})
    assert run(choose.named_act(model, "m", "q")) == ""


def test_answer_leaves_out_a_failed_summary():
    selection = choose.Selection(found=[(("BNS", "329"), "trespass")])
    model = FakeModel("The punishment is death.")
    answer = collect(
        choose.stream_answer(
            model, "m", "trespass", selection, sections, summaries=True
        )
    )
    assert "punishment is death" not in answer
    assert choose.NO_SUMMARY in answer
    assert sections[("BNS", "329")]["text"] in answer
