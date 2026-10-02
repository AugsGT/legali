"""
Compares what the app shows the model of each section, its start ("start only"),
with a version that adds a punishment sentence that would be cut off. The model's
choice can depend on the requests before it, so every question set is run in
three orders. The version was not kept: see
reports/punishment_clause_report.md.

    python training/test_question_order.py run       # the model chooses (hours)
    python training/test_question_order.py report

It needs the candidate lists made by "test_retrieval_options.py search". Results
are in training/outputs/runs/clause.
"""

import argparse
import asyncio
import contextlib
import io
import json
import random
import re
import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

TRAINING_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = TRAINING_DIR / "outputs" / "runs" / "clause"
sys.path.append(str(TRAINING_DIR.parent))

import chromadb
import manifest
from evaluate_app import save
from test_retrieval_options import (DEV, REPORTED, as_keys, key_names,
                                    load_candidates, right)

from backend.app import choose, rag, staged

VERSIONS = ["start only", "with punishment"]
ORDERS = ["as filed", "reversed", "shuffled"]
# The most the punishment sentence takes of a candidate's characters
PUNISHMENT_CHARS = 350
PUNISHMENT_WORDS = re.compile(r"\bshall(?: also)? be punished\b")


def ordered(questions, order):
    questions = list(questions)
    if order == "reversed":
        questions.reverse()
    if order == "shuffled":
        random.Random(1).shuffle(questions)
    return questions


def punishment_sentence(text):
    """The first sentence that says "shall be punished", or an empty string."""
    found = PUNISHMENT_WORDS.search(text)
    if not found:
        return ""
    before = text.rfind(". ", 0, found.start())
    start = 0 if before == -1 else before + len(". ")
    after = text.find(". ", found.end())
    end = len(text) if after == -1 else after + 1
    return text[start:end]


def with_punishment(section):
    """
    A candidate with the start of its section. If that leaves out how the act is
    punished, the punishment sentence is added, in place of some of the start.
    """
    text = section["text"]
    start = staged.shorten(text, choose.CANDIDATE_CHARS)
    sentence = punishment_sentence(text)
    if sentence and not PUNISHMENT_WORDS.search(start):
        sentence = staged.shorten(sentence, PUNISHMENT_CHARS)
        gap = " ... "
        room = choose.CANDIDATE_CHARS - len(sentence) - len(gap)
        start = staged.shorten(text, room) + gap + sentence
    return f"{section['title']}\n{start}"


def unload():
    """Starts the model afresh, so that no run inherits another's requests."""
    address = "http://127.0.0.1:11434/api/generate"
    body = json.dumps({"model": rag.CHOOSE_MODEL, "keep_alive": 0}).encode()
    urllib.request.urlopen(address, body).read()


async def run(args):
    results = load_candidates()
    questions = [(name, item) for name in DEV + REPORTED for item in results[name]]
    with contextlib.redirect_stdout(io.StringIO()):
        sections = rag.staged.load_sections()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / "choices.jsonl"
    if path.exists():
        raise SystemExit(f"{path} already exists. Move it away first")
    index = chromadb.PersistentClient(path=str(rag.DB_DIR))
    system = SimpleNamespace(collection=index.get_collection(rag.COLLECTION_NAME))
    candidates = TRAINING_DIR / "outputs" / "runs" / "m6" / "candidates.json"
    made = manifest.build(system, {"candidates": candidates})
    made["settings"]["punishment_chars"] = PUNISHMENT_CHARS
    save(OUTPUT_DIR / "manifest.json", made)
    usual = choose.describe

    async with rag.new_client() as client:
        tokens = []

        async def create(**options):
            response = await client.chat.completions.create(**options)
            tokens.append(response.usage.prompt_tokens)
            return response

        recording = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        with open(path, "w", encoding="utf-8") as out:
            for order in ORDERS:
                for version in VERSIONS:
                    choose.describe = (
                        usual if version == "start only" else with_punishment
                    )
                    unload()
                    await asyncio.sleep(3)
                    for name, item in ordered(questions, order):
                        row = {
                            "version": version,
                            "order": order,
                            "set": name,
                            "question": item["question"],
                        }
                        tokens.clear()
                        try:
                            chosen = await choose.pick(
                                recording, rag.CHOOSE_MODEL, item["question"],
                                as_keys(item["lists"]["app"]), sections,
                            )  # fmt: skip
                            row["chosen"] = key_names(chosen)
                        except choose.UnreadableReply:
                            row["failed"] = "unreadable reply"
                        row["prompt_tokens"] = max(tokens, default=0)
                        out.write(json.dumps(row, ensure_ascii=False) + "\n")
                        out.flush()
                    print(f"chosen: {version}, {order}", flush=True)


def report(args):
    results = load_candidates()
    with open(OUTPUT_DIR / "choices.jsonl", "r", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    choices = {
        (r["version"], r["order"], r["set"], r["question"]): r for r in rows
    }
    old, new = VERSIONS

    def count(version, order, names):
        return sum(
            right(choices[(version, order, name, q["question"])], q)
            for name in names
            for q in results[name]
            if q["correct"]
        )

    lines = ["# Punishment sentence: measurements", ""]
    lines += [f"| First choice right | order | {old} | {new} |", "|---|---|---|---|"]
    for label, names in [
        ("dev + dev unseen (204)", ["dev", "dev unseen"]),
        ("random (52)", ["random"]),
        ("generated (96)", ["generated"]),
    ]:
        for order in ORDERS:
            lines.append(
                f"| {label} | {order} | {count(old, order, names)} "
                f"| {count(new, order, names)} |"
            )

    lines += ["", f"| Should-refuse accepted (30) | {old} | {new} |", "|---|---|---|"]
    for order in ORDERS:
        accepted = [
            sum(
                bool(choices[(v, order, "oos dev", q["question"])].get("chosen"))
                for q in results["oos dev"]
            )
            for v in VERSIONS
        ]
        lines.append(f"| {order} | {accepted[0]} | {accepted[1]} |")

    keys = [(name, q["question"]) for name in DEV + REPORTED for q in results[name]]
    lines += ["", "## How much the order changes the choice", ""]
    lines.append(f"Questions (of {len(keys)}) that differ from the order as filed.")
    lines += ["", "| Version | order | first choice | any choice |", "|---|---|---|---|"]
    for version in VERSIONS:
        for order in ORDERS[1:]:
            pairs = [
                (
                    choices[(version, ORDERS[0], *k)].get("chosen") or [],
                    choices[(version, order, *k)].get("chosen") or [],
                )
                for k in keys
            ]
            first = sum(a[:1] != b[:1] for a, b in pairs)
            different = sum(a != b for a, b in pairs)
            lines.append(f"| {version} | {order} | {first} | {different} |")

    lines += ["", "## Prompts", ""]
    for version in VERSIONS:
        mine = [r for r in rows if r["version"] == version]
        lines.append(
            f"- {version}: longest {max(r['prompt_tokens'] for r in mine)} tokens, "
            f"failed calls {sum('failed' in r for r in mine)}"
        )
    path = OUTPUT_DIR / "report.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["run", "report"])
    args = parser.parse_args()
    if args.step == "run":
        asyncio.run(run(args))
    else:
        report(args)


if __name__ == "__main__":
    main()
