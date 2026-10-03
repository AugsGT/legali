"""
Writes and checks the plain-words summaries again, for the sections chosen in a
saved evaluation run, and compares how much the checking step had to remove. Use
it after changing the summary prompt or verify.py.

This counts what verify.py rejects. It does not show that what remains is right.

Run from the project root (Ollama must be running):
    python training/test_summaries.py --name phase2
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = TRAINING_DIR / "outputs" / "eval"
sys.path.append(str(TRAINING_DIR.parent))

from openai import AsyncOpenAI

from backend.app import choose, staged, verify
from make_questions import OLLAMA_URL

MODEL = "qwen2.5:7b-instruct"


def totals(checks):
    return {
        "summaries": len(checks),
        "withheld": sum(not c["shown"] for c in checks),
        "sentences removed": sum(len(c["removed"]) for c in checks),
        "removed for adding police": sum(
            "police" in reason for c in checks for _, reason in c["removed"]
        ),
        "sentences shown": sum(
            len(verify.split_sentences(c["shown"])) for c in checks if c["shown"]
        ),
    }


async def run(name):
    with open(OUTPUT_DIR / f"{name}.json", encoding="utf-8") as f:
        results = json.load(f)
    sections = staged.load_sections()
    old, new = [], []
    async with AsyncOpenAI(base_url=OLLAMA_URL, api_key="local") as client:
        for rows in results.values():
            for row in rows:
                for check in row["checks"]:
                    key = tuple(check["section"])
                    before = len(new)
                    stream = choose.stream_section(
                        client, MODEL, row["question"], key, sections, new
                    )
                    async for _ in stream:
                        pass
                    if len(new) > before:
                        old.append(check)
    with open(OUTPUT_DIR / f"{name}_summaries.json", "w", encoding="utf-8") as f:
        json.dump(new, f, indent=2, ensure_ascii=False)
    before, after = totals(old), totals(new)
    for key, value in after.items():
        print(f"{key:28}{value}   (was {before[key]})")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True, help="name of a saved evaluation")
    asyncio.run(run(parser.parse_args().name))


if __name__ == "__main__":
    main()
