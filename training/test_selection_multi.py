"""
Compares ways of handling a question with several parts, on the dev questions in
data/selection_multi_dev.json. They are AI written and not reviewed by a lawyer.

  split      "as now", or the split prompt told to name things again
  part sees  only its own part, or also the whole question
  order      the whole question's section first (as before), or the parts' first

Run from the project root (Ollama must be running):
    python training/test_selection_multi.py
"""

import asyncio
import contextlib
import io
import json
import os
from pathlib import Path

os.environ.setdefault("SEARCH_DEVICE", "cpu")

# evaluate_search adds the project root to the import path
from evaluate_search import TRAINING_DIR

from openai import AsyncOpenAI

from backend.app import choose
from backend.app.rag import CHOOSE_MODEL, MIN_RELEVANCE, LegalRAG
from make_questions import OLLAMA_URL

OUTPUT_DIR = TRAINING_DIR / "outputs" / "selection"

NAMING_SPLIT = choose.SPLIT_PROMPT.replace(
    "facts it needs.",
    'facts it needs. Do not use words\nlike "it" or "that" for something named '
    "elsewhere: name it again.",
)
assert NAMING_SPLIT != choose.SPLIT_PROMPT
WHOLE_NOTE = '{part} (This is one part of a longer question: "{whole}")'


async def collect(client, system, question):
    """Every pick that any of the variants needs, for one question."""
    search = (system.retrieve, system.examples, system.sections, MIN_RELEVANCE)
    found = {"whole": await choose.find_one(client, CHOOSE_MODEL, question, *search)}
    original = choose.SPLIT_PROMPT
    for split, prompt in [("as now", original), ("naming", NAMING_SPLIT)]:
        choose.SPLIT_PROMPT = prompt
        parts = await choose.split_question(client, CHOOSE_MODEL, question)
        choose.SPLIT_PROMPT = original
        alone, told = [], []
        for part in parts:
            alone.append(await choose.find_one(client, CHOOSE_MODEL, part, *search))
            candidates = choose.find_candidates(part, *search)
            note = WHOLE_NOTE.format(part=part, whole=question)
            told.append(
                await choose.pick(
                    client, CHOOSE_MODEL, note, candidates, system.sections
                )
            )
        found[split] = {"parts": parts, "own part": alone, "whole too": told}
    return found


def arrange(whole, picks, order):
    """The sections explained and the ones only listed, as find_sections does."""
    first = [p[0] for p in picks if p]
    if order == "whole first" or not first:
        first = whole[:1] + first
    explained = list(dict.fromkeys(first))[: choose.MAX_PARTS]
    related = [key for key in whole if key not in explained][: choose.MAX_OTHERS]
    return explained, related


async def run():
    with open(TRAINING_DIR / "data" / "selection_multi_dev.json", encoding="utf-8") as f:
        questions = json.load(f)["questions"]
    with contextlib.redirect_stdout(io.StringIO()):
        system = LegalRAG()
    rows = []
    async with AsyncOpenAI(base_url=OLLAMA_URL, api_key="local") as client:
        for item in questions:
            rows.append({**item, **await collect(client, system, item["question"])})
            print(".", end="", flush=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_DIR / "multi.json", "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2, ensure_ascii=False)

    total = len(rows)
    print(f"\nof {total} questions, each needing two sections")
    print("split    part sees   order         first ok  all listed  all explained  extra")
    for split in ["as now", "naming"]:
        for sees in ["own part", "whole too"]:
            for order in ["whole first", "parts first"]:
                first = listed = both = extra = 0
                for row in rows:
                    explained, related = arrange(row["whole"], row[split][sees], order)
                    shown = [f"{a} {n}" for a, n in explained]
                    others = [f"{a} {n}" for a, n in related]
                    needed = set(row["required"])
                    first += bool(shown) and shown[0] in needed
                    listed += needed <= set(shown + others)
                    both += needed <= set(shown)
                    extra += len(set(shown) - needed)
                print(
                    f"{split:9}{sees:12}{order:14}{first:>8}{listed:>12}"
                    f"{both:>15}{extra:>7}"
                )


if __name__ == "__main__":
    Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
    asyncio.run(run())
