"""
Tests the search-and-choose pipeline (backend/app/choose.py): is the section it
puts first an accepted one?

Run from the project root (Ollama must be running):
    python training/test_pipeline.py
Set SEARCH_DEVICE=cpu first, so that the model gets the graphics card.
    python training/test_pipeline.py --sets random handwritten plain generated
"""

import argparse
import asyncio
import contextlib
import io
import json
import sys
import time
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
sys.path.append(str(TRAINING_DIR.parent))

from openai import AsyncOpenAI

from backend.app import choose, staged
from backend.app.rag import CHOOSE_MODEL, LegalRAG
from make_questions import OLLAMA_URL
from test_questions import QUESTIONS


def read(name):
    with open(TRAINING_DIR / "data" / name, "r", encoding="utf-8") as f:
        return json.load(f)


def load_sets():
    """Each set is a list of (question, accepted sections)."""
    return {
        "random": [(q["question"], q["correct"]) for q in read("random_questions.json")],
        "handwritten": [
            (q, [" ".join(e)] if e else []) for q, e in QUESTIONS
        ],
        "plain": [
            (q, [p["section"]] + p["also_ok"])
            for p in read("plain_questions.json")
            for q in p["test"]
        ],
        "generated": [
            (q["question"], [f"{q['act']} {q['number']}"])
            for q in read("everyday_val.json")
        ],
    }


async def run(args):
    with contextlib.redirect_stdout(io.StringIO()):
        rag = LegalRAG()
    examples = choose.ExampleIndex()
    sections = staged.load_sections()
    results = {}

    async with AsyncOpenAI(base_url=OLLAMA_URL, api_key="local") as client:
        for name in args.sets:
            rows = []
            start = time.time()
            for question, correct in load_sets()[name]:
                selection = await choose.find_sections(
                    client, args.model, question, rag.retrieve, examples, sections
                )
                chosen = [f"{act} {number}" for act, number in selection.keys()]
                rows.append(
                    {"question": question, "correct": correct, "chosen": chosen}
                )
            results[name] = rows

            answerable = [r for r in rows if r["correct"]]
            others = [r for r in rows if not r["correct"]]
            right = sum(bool(r["chosen"]) and r["chosen"][0] in r["correct"] for r in answerable)
            listed = sum(bool(set(r["chosen"]) & set(r["correct"])) for r in answerable)
            refused = sum(not r["chosen"] for r in answerable)
            line = (
                f"{name}: right {right} of {len(answerable)}, wrong "
                f"{len(answerable) - right - refused}, refused {refused}; "
                f"right section listed {listed}"
            )
            if others:
                line += (
                    f"; out of scope refused "
                    f"{sum(not r['chosen'] for r in others)} of {len(others)}"
                )
            print(f"{line}; {(time.time() - start) / len(rows):.1f}s each", flush=True)

            with open(
                TRAINING_DIR / "outputs" / "pipeline.json", "w", encoding="utf-8"
            ) as f:
                json.dump(results, f, indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=CHOOSE_MODEL)
    parser.add_argument("--sets", nargs="+", default=["random", "handwritten"])
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
