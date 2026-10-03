"""
Tests the staged pipeline (backend/app/staged.py). Needs Ollama running.

Run from the project root:
    python training/test_staged.py
"""

import argparse
import asyncio
import contextlib
import io
import json
import os
import sys
import time
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
sys.path.append(str(TRAINING_DIR.parent))

# These must be set before the app is imported
os.environ["ANSWER_MODE"] = "staged"
os.environ.setdefault("STAGED_MODEL", "qwen2.5:7b-instruct")

from backend.app.rag import LegalRAG
from test_questions import QUESTIONS

LAND_QUESTION = ("My neighbour stole my land. What should I do?", ("BNS", "329"))


async def ask(rag, question):
    answer, citations = "", []
    # The app prints debug lines, which would hide the results
    with contextlib.redirect_stdout(io.StringIO()):
        async for event in rag.stream_search(question):
            data = json.loads(event.removeprefix("data: ").strip())
            if "error" in data:
                raise SystemExit(data["error"])
            answer += data.get("chunk", "")
            citations += data.get("citations", [])
    return answer, citations


async def run(samples):
    with contextlib.redirect_stdout(io.StringIO()):
        rag = LegalRAG()

    with open(TRAINING_DIR / "data" / "everyday_val.json", "r", encoding="utf-8") as f:
        generated = [
            (q["question"], (q["act"], str(q["number"]))) for q in json.load(f)
        ]
    sets = {
        "land": [LAND_QUESTION],
        "handwritten": [item for item in QUESTIONS if item[1]],
        "out of scope": [item for item in QUESTIONS if not item[1]],
        "generated": generated[:samples],
    }

    results = []
    for name, questions in sets.items():
        shown, cited, refused = 0, 0, 0
        start = time.time()
        for question, expected in questions:
            answer, citations = await ask(rag, question)
            sections = [c["id"] for c in citations]
            if expected:
                shown += f"{expected[0]}-{expected[1]}" in sections
                cited += f"[Section {expected[1]}]" in answer
            refused += "does not contain information" in answer
            results.append(
                {
                    "set": name,
                    "question": question,
                    "expected": expected,
                    "sections": sections,
                    "answer": answer,
                }
            )
            print(f"  {question[:60]} -> {sections}", flush=True)
        seconds = (time.time() - start) / len(questions)
        print(
            f"{name}: expected section kept {shown}/{len(questions)}, "
            f"cited {cited}/{len(questions)}, refused {refused}, "
            f"{seconds:.0f} seconds each",
            flush=True,
        )

        out_file = TRAINING_DIR / "outputs" / "staged.json"
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=int, default=30)
    args = parser.parse_args()
    asyncio.run(run(args.samples))


if __name__ == "__main__":
    main()
