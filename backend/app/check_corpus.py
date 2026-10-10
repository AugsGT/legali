"""
Compares the corpus with the official Gazette PDFs, word by word.

It reads every character of the middle column again, of any size, and does not
use the parser's rules about headings. So a line the parser wrongly leaves out is
reported here.

Run from the project root:
    python backend/app/check_corpus.py

What it cannot show: that punctuation is right, that words are in the right
section, that text outside the middle column was not needed, or that the law is
still in force.
"""

import difflib
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pdfplumber

sys.path.append(str(Path(__file__).resolve().parent.parent.parent))

from backend.app import parse_gazette as gazette
from backend.app.parse_schedule import COLUMNS

# Printed after the last section of an Act
AFTER_THE_LAW = r"THE (FIRST )?SCHEDULE$|S\.K\.G|DIWAKAR|[—_]{4,}"
# No Act ends before this page, so an earlier match is not the end
SHORTEST_ACT = 40


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def in_column(obj):
    if obj["object_type"] != "char":
        return True
    inside = gazette.BODY_LEFT - 1 <= obj["x0"] < gazette.BODY_RIGHT
    return obj["top"] > gazette.HEADER_BOTTOM and inside


def pdf_words(path):
    """
    The words of the sections, in printed order. Also returns the large characters
    found outside the middle column, which neither this check nor the parser reads.
    """
    found, outside = [], []
    started = False
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for line in page.filter(in_column).extract_text_lines(
                x_tolerance=1.5, return_chars=False
            ):
                text = line["text"].strip()
                if not started:
                    started = bool(re.match(r"1\s*\.\s*\(1\)", text))
                if not started:
                    continue
                if page.page_number > SHORTEST_ACT and re.match(AFTER_THE_LAW, text):
                    return found, outside
                found += words(text)
            if started:
                outside += [
                    (page.page_number, char["text"])
                    for char in page.chars
                    if char["size"] >= 9
                    and char["text"].strip()
                    and char["top"] > gazette.HEADER_BOTTOM
                    and not in_column(char)
                ]
    return found, outside


def corpus_words(corpus, act):
    found = []
    for item in corpus:
        if item["act"] == act and "rows" not in item:
            found += [str(item["number"])] + words(item["text"])
    return found


def compare(printed, stored):
    """
    Returns (missing, added, runs). missing counts words in the PDF but not in the
    corpus, and added the opposite. Words that only moved, as in a table, cancel
    out. runs lists the places that differ, for a person to read.
    """
    matcher = difflib.SequenceMatcher(None, printed, stored, autojunk=False)
    only_printed, only_stored, runs = Counter(), Counter(), []
    for tag, a, b, c, d in matcher.get_opcodes():
        if tag != "equal":
            only_printed.update(printed[a:b])
            only_stored.update(stored[c:d])
            runs.append((" ".join(printed[a:b]), " ".join(stored[c:d])))
    return only_printed - only_stored, only_stored - only_printed, runs


def check_schedule(corpus, path):
    """
    Words printed inside the First Schedule's table (Part I) that are in none of
    its rows. It does not show that each word is in the right column.
    """
    printed = Counter()
    started = False
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            lines = page.extract_text_lines(x_tolerance=1.5, return_chars=False)
            compact = [(line, line["text"].replace(" ", "")) for line in lines]
            if not started:
                started = any("THEFIRSTSCHEDULE" in text for _, text in compact)
                if not started:
                    continue
            tops = [line["bottom"] for line, text in compact if text == "123456"]
            ends = [
                line["top"] - 1
                for line, text in compact
                if "CLASSIFICATIONOFOFFENCESAGAINSTOTHERLAWS" in text
            ]
            bottom = ends[0] if ends else page.height
            if tops:
                printed.update(
                    word["text"]
                    for word in page.extract_words(x_tolerance=1.5)
                    if tops[0] < word["top"] < bottom
                )
            if ends:
                break

    stored = Counter()
    for item in corpus:
        for row in item.get("rows", []):
            for column in COLUMNS:
                stored.update(row[column].split())
    return printed - stored


def check(corpus, skipped):
    """
    For each Act: words that are neither in the corpus nor in a line the parser
    listed as left out, words the corpus has but the PDF does not, and large
    characters outside the middle column.
    """
    results = {}
    for act, (file_name, _) in gazette.ACTS.items():
        printed, outside = pdf_words(gazette.PDF_DIR / file_name)
        missing, added, runs = compare(printed, corpus_words(corpus, act))
        listed = Counter()
        # Chapter headings are printed in small capitals. They are kept whole in
        # the "chapter" of each section.
        for chapter in {item["chapter"] for item in corpus if item["act"] == act}:
            listed.update(words(chapter))
        for line in skipped:
            if line["act"] == act:
                listed.update(words(line["text"]))
        results[act] = {
            "printed": len(printed),
            "unexplained": missing - listed,
            "added": added,
            "outside": outside,
            "runs": runs,
        }
    return results


def main():
    with open(gazette.OUTPUT_FILE, "r", encoding="utf-8") as f:
        corpus = json.load(f)
    with open(gazette.SKIPPED_FILE, "r", encoding="utf-8") as f:
        skipped = json.load(f)

    problems = 0
    for act, result in check(corpus, skipped).items():
        print(f"{act}: {result['printed']} words in the PDF")
        print(f"  not in the corpus and not listed: {dict(result['unexplained'])}")
        print(f"  in the corpus but not the PDF:    {dict(result['added'])}")
        print(f"  large characters outside column:  {len(result['outside'])}")
        problems += sum(result["unexplained"].values()) + sum(result["added"].values())
    missing = check_schedule(corpus, gazette.PDF_DIR / gazette.ACTS["BNSS"][0])
    print(f"First Schedule words not in any row: {dict(missing)}")
    problems += sum(missing.values())
    if problems:
        raise SystemExit("The corpus does not match the PDFs")
    print("Every word is in the corpus or in a listed line.")


if __name__ == "__main__":
    main()
