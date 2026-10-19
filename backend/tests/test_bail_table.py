"""
Checks the bail and arrest lines the app shows. No model is needed.

The expected values in OFFICIAL_ROWS were read by eye from page 181 of the
Gazette copy of the BNSS (backend/data/official/bnss.pdf), not from the parsed
data, so they check the parser too.
"""

import asyncio

import pytest

from backend.app import choose, staged

sections = staged.load_sections()
TABLE_SECTIONS = [
    ("BNS", number)
    for act, number in sections
    if act == "BNS" and choose.has_table((act, number), sections)
]

FIRST = "Magistrate of the first class"
ANY = "Any Magistrate"
OFFICIAL_ROWS = {
    "296": [("Cognizable", "Bailable", ANY)],
    "298": [("Cognizable", "Non-bailable", ANY)],
    "299": [("Cognizable", "Non-bailable", FIRST)],
    "302": [("Non-cognizable", "Bailable", ANY)],
    "303": [
        ("Cognizable", "Non-bailable", ANY),
        ("Non-cognizable", "Bailable", ANY),
    ],
    "304": [("Cognizable", "Non-bailable", ANY)],
    "307": [("Cognizable", "Non-bailable", FIRST)],
}


class NoModel:
    """Fails the test if the app asks the model anything."""

    def __getattr__(self, name):
        raise AssertionError("the model must not be used here")


def render(question, key):
    async def collect():
        selection = choose.Selection(found=[(key, question)])
        pieces = choose.stream_answer(
            NoModel(), "none", question, selection, sections
        )
        return "".join([piece async for piece in pieces])

    return asyncio.run(collect())


def test_table_covers_many_offences():
    assert len(TABLE_SECTIONS) > 250


@pytest.mark.parametrize("number", OFFICIAL_ROWS)
def test_rows_match_the_official_page(number):
    lines = choose.table_lines(("BNS", number), sections).splitlines()
    assert len(lines) == len(OFFICIAL_ROWS[number])
    for line, (cognizable, bailable, court) in zip(lines, OFFICIAL_ROWS[number]):
        assert f": {cognizable}. {bailable}. Tried by: {court}." in line


def test_every_row_has_complete_values():
    for key in TABLE_SECTIONS:
        for row in sections[choose.table_key(key)]["rows"]:
            assert row["offence"].strip()
            assert row["cognizable"].startswith(("Cognizable", "Non-", "According"))
            assert row["bailable"].startswith(("Bailable", "Non-", "According"))
            assert "Magistrate" in row["court"] or "Court" in row["court"] or (
                "court" in row["court"]
            )


def test_theft_answer_keeps_the_exception_and_the_punishment():
    answer = render("Is theft bailable?", ("BNS", "303"))
    assert "Non-bailable" in answer
    assert "less than 5,000 rupees: Non-cognizable. Bailable" in answer
    # Punishment and its conditions come from the quoted section itself
    assert "up to three years" in answer or "extend to three years" in answer
    assert "community service" in answer


def test_every_table_answer_quotes_the_whole_section():
    for key in TABLE_SECTIONS:
        answer = render("Is this bailable?", key)
        assert sections[key]["text"] in answer, key
        assert choose.table_lines(key, sections) in answer, key


def test_lower_value_theft_row_comes_with_its_conditions():
    all_sections = staged.load_sections()
    found = choose.table_conditions(("BNS", "303"), all_sections)
    assert "convicted for the first time" in found
    assert "return of the value of property or restoration" in found
    assert choose.table_conditions(("BNS", "304"), all_sections) == ""


@pytest.mark.parametrize(
    "question, expected",
    [
        ("Which court tries a case of theft?", True),
        ("What court will hear a murder case?", True),
        ("Is theft bailable?", True),
        ("What can a court do if I miss a hearing?", False),
        ("What is the punishment for theft?", False),
    ],
)
def test_questions_answered_by_the_table(question, expected):
    assert choose.asks_the_table(question) == expected
