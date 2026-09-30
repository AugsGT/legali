"""
Tries another model for the answering step, with the app's own search.

Run from the project root (Ollama must be running):
    python training/test_answer_model.py --model legali
    python training/test_answer_model.py --model qwen2.5:7b-instruct
    python training/test_answer_model.py --model qwen2.5:7b-instruct --prompt choose

For a cloud model, add --base-url and set LLM_API_KEY. The test questions are
then sent to that company.
"""

import argparse
import contextlib
import gc
import io
import json
import os
import re
import sys
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
sys.path.append(str(TRAINING_DIR.parent))

import torch
from openai import OpenAI

from backend.app.prompts import build_user_prompt, choose_system_prompt
from backend.app.rag import LegalRAG
from make_questions import OLLAMA_URL
from test_questions import QUESTIONS, search

REFUSAL = "The provided legal material does not contain information to answer this query."

# An alternative to the app's prompt, which asks the model to quote the law
CHOOSE_PROMPT = f"""You answer questions about Indian criminal law using only the
sections given to you. Several sections are given and most of them may not apply.
1. Decide which section applies to the facts in the question.
2. Explain in plain words what it means for this person. Cite it like this:
   [Section 303]. Cite the section that applies before any other.
3. Do not add any law, step or punishment that the sections do not state.
4. If none of the sections applies, reply with exactly this sentence:
   {REFUSAL}"""

# Real questions about problems, with no single agreed answer. Read these.
TO_READ = [
    "What to do if someone steals money from me",
    "Someone took money out of my bag without my permission. What is the offence?",
    "My neighbour stole my land. What should I do?",
    "My neighbour moved the boundary fence into my property. What can I do?",
    "Someone forcibly occupied my land yesterday. How can I recover possession?",
    "What should I do if police refuse to register my FIR?",
    "Someone transferred ₹25,000 from my bank account without permission. What should I do?",
    "My tenant refuses to vacate after the rental agreement expires. What can I do?",
]


def load_questions():
    """Each set is a list of (question, accepted sections)."""
    with open(TRAINING_DIR / "data" / "everyday_val.json", "r", encoding="utf-8") as f:
        generated = json.load(f)
    with open(TRAINING_DIR / "data" / "plain_questions.json", "r", encoding="utf-8") as f:
        problems = json.load(f)
    with open(TRAINING_DIR / "data" / "random_questions.json", "r", encoding="utf-8") as f:
        random_set = json.load(f)
    return {
        "random": [
            (q["question"], [name.split() for name in q["correct"]])
            for q in random_set
        ],
        "handwritten": [(q, [list(e)]) for q, e in QUESTIONS if e],
        "out of scope": [(q, []) for q, e in QUESTIONS if not e],
        "to read": [(q, []) for q in TO_READ],
        "plain test": [
            (q, [name.split() for name in [p["section"]] + p["also_ok"]])
            for p in problems
            for q in p["test"]
        ],
        "generated": [
            (q["question"], [[q["act"], str(q["number"])]]) for q in generated
        ],
    }


def search_all(sets):
    """Searches once, then frees the GPU for the answering model."""
    with contextlib.redirect_stdout(io.StringIO()):
        rag = LegalRAG()
    rows = []
    for name, questions in sets.items():
        for question, correct in questions:
            with contextlib.redirect_stdout(io.StringIO()):
                context, found = search(rag, question)
            rows.append(
                {
                    "set": name,
                    "question": question,
                    "correct": [number for _, number in correct],
                    "found": any(tuple(c) in found for c in correct),
                    "sections": [f"{act} {number}" for act, number in found],
                    "context": context,
                }
            )
    del rag
    gc.collect()
    torch.cuda.empty_cache()
    return rows


def score(row, answer):
    row["answer"] = answer
    cited = re.findall(r"\[Section\s+(\d+)", answer)
    row["refused"] = (
        "does not contain information" in answer or "no information" in answer[:200]
    )
    row["right"] = bool(cited) and cited[0] in row["correct"]


def print_table(rows):
    for name in ["random", "handwritten", "plain test", "generated"]:
        part = [r for r in rows if r["set"] == name and r["correct"]]
        if not part:
            continue
        found = sum(r["found"] for r in part)
        right = sum(r["right"] for r in part)
        refused = sum(r["refused"] and not r["right"] for r in part)
        print(f"{name} ({len(part)}): found {found}, right {right}, "
              f"wrong {len(part) - right - refused}, refused {refused}")
    part = [
        r for r in rows
        if r["set"] in ("random", "out of scope") and not r["correct"]
    ]
    if part:
        print(f"out of scope: refused {sum(r['refused'] for r in part)} of {len(part)}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default=OLLAMA_URL)
    parser.add_argument("--prompt", choices=["app", "choose"], default="app")
    parser.add_argument("--sets", nargs="+", help="for example: random handwritten")
    args = parser.parse_args()

    client = OpenAI(base_url=args.base_url, api_key=os.getenv("LLM_API_KEY") or "local")
    sets = load_questions()
    if args.sets:
        sets = {name: sets[name] for name in args.sets}
    rows = search_all(sets)
    short_name = re.sub(r"[^a-zA-Z0-9]+", "_", args.model)
    out_file = TRAINING_DIR / "outputs" / f"answers_{short_name}_{args.prompt}.json"

    for i, row in enumerate(rows, start=1):
        system = CHOOSE_PROMPT
        if args.prompt == "app":
            system = choose_system_prompt(row["question"])
        response = client.chat.completions.create(
            model=args.model,
            messages=[
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": build_user_prompt(row["context"], row["question"]),
                },
            ],
            temperature=0,
            max_tokens=400,
        )
        score(row, response.choices[0].message.content)
        # Saved as it goes, so a stopped run can still be read
        if i % 20 == 0 or i == len(rows):
            with open(out_file, "w", encoding="utf-8") as f:
                json.dump(rows[:i], f, indent=2, ensure_ascii=False)
            print(f"{i}/{len(rows)}", flush=True)

    print(f"\n{args.model}, {args.prompt} prompt")
    print_table(rows)
    print(f"Answers saved to {out_file}")


if __name__ == "__main__":
    main()
