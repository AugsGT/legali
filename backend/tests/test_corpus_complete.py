"""
The corpus must hold the whole of the law that is printed in the Gazette PDFs.

The first tests need only the corpus. The others read the PDFs and are skipped
when backend/data/official does not have them (see backend/data/README.md).

A word-by-word match is not proof that the corpus is right: see
backend/app/check_corpus.py for what it cannot show.
"""

import json
import re
from pathlib import Path

import pytest

from backend.app import check_corpus, parse_gazette, staged

ROOT = Path(__file__).resolve().parent.parent.parent
# The lines left out of sections, read through once: headings and page furniture.
# A new line here means the parser now leaves out something else.
APPROVED = Path(__file__).resolve().parent / "approved_skipped_lines.json"
PDF_DIR = ROOT / "backend" / "data" / "official"


@pytest.fixture(scope="module")
def sections():
    return staged.load_sections()


@pytest.mark.parametrize(
    "act, number, words",
    [
        ("BNS", "2", "clause (45) of section 2 of the Companies Act, 2013."),
        ("BNS", "113", "(i) death of, or injury to, any person or persons; or"),
        ("BNS", "113", "(ii) loss of, or damage to, or destruction of, property; or"),
        ("BNSS", "2", "(i) in relation to any State, the High Court for that State;"),
        ("BNSS", "35", "(b) for proper investigation of the offence; or"),
        ("BNSS", "129", "(a) the Drugs and Cosmetics Act, 1940;"),
        ("BNSS", "129", "(d) the Essential Commodities Act, 1955;"),
        ("BNSS", "129", "(e) the Protection of Civil Rights Act, 1955;"),
    ],
)
def test_clauses_once_lost_are_present(sections, act, number, words):
    assert words in sections[(act, number)]["text"]


@pytest.mark.parametrize(
    "act, number, heading",
    [
        ("BNS", "44", "of abetment"),
        ("BNS", "356", "Of breach of contract to attend on"),
    ],
)
def test_headings_are_not_part_of_a_section(sections, act, number, heading):
    assert heading not in sections[(act, number)]["text"]


def test_every_section_is_there(sections):
    for act, (_, total) in parse_gazette.ACTS.items():
        for number in range(1, total + 1):
            assert sections[(act, str(number))]["text"].strip()
            assert sections[(act, str(number))]["title"].strip()


def test_compounding_table_keeps_its_columns(sections):
    text = sections[("BNSS", "359")]["text"]
    rows = [line.split(" | ") for line in text.split("\n") if " | " in line]
    number = r"\d+(\(\w+\))?"
    headings = [row for row in rows if row[0] == "Offence"]
    others = [row for row in rows if row[0] != "Offence"]
    assert len(headings) == 2
    # Counted on pages 108 to 111 of the Gazette PDF: 37 rows, then 13 rows
    second = rows.index(headings[1])
    assert (second - 1, len(rows) - second - 1) == (37, 13)
    for offence, section, person in others:
        assert offence.endswith(".")
        assert re.fullmatch(rf"{number}(, ?{number})*", section)
        assert person.endswith(".")
    assert ["Theft.", "303(2)", "The owner of the property stolen."] in others


@pytest.fixture(scope="module")
def parsed():
    """The PDFs parsed again, with the lines that were left out."""
    if not (PDF_DIR / "bns.pdf").exists():
        pytest.skip("the official PDFs are not here")
    corpus, skipped = [], []
    for act, (file_name, total) in parse_gazette.ACTS.items():
        corpus += parse_gazette.parse_act(act, PDF_DIR / file_name, total, skipped)
    corpus += parse_gazette.parse_schedule(PDF_DIR / "bnss.pdf")
    return corpus, skipped


def test_only_approved_lines_are_left_out(parsed):
    with open(APPROVED, "r", encoding="utf-8") as f:
        assert parsed[1] == json.load(f)


def test_stored_corpus_is_what_the_parser_makes(parsed):
    with open(ROOT / parse_gazette.OUTPUT_FILE, "r", encoding="utf-8") as f:
        assert json.load(f) == parsed[0]


def test_corpus_matches_the_pdfs_word_for_word(parsed, monkeypatch):
    monkeypatch.chdir(ROOT)
    corpus, skipped = parsed
    for act, result in check_corpus.check(corpus, skipped).items():
        assert not result["unexplained"], act
        assert not result["added"], act
    assert not check_corpus.check_schedule(corpus, PDF_DIR / "bnss.pdf")
