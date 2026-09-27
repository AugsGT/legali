"""
Runs question sets through the app and records what it really did (tracer.py).
Each run gets its own folder in training/outputs/runs with:

    manifest.json   code, data, index, model, prompt and settings versions
    results.json    for each question: searches, candidates in order, scores,
                    prompts, replies, final selection and answer
    scores.json     the measurements below

Run from the project root (Ollama must be running):
    python training/evaluate_app.py --name baseline
    python training/evaluate_app.py --name second --compare baseline
    python training/evaluate_app.py --name pilot --file path/to/questions.json

None of the built-in question sets has been reviewed by a lawyer, and most were
written by an AI. "Correct" means the section matches what the question writer
expected. Nothing here measures whether an answer is right in law.
"""

import argparse
import asyncio
import contextlib
import hashlib
import io
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("SEARCH_DEVICE", "cpu")

TRAINING_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = TRAINING_DIR / "outputs" / "runs"
sys.path.append(str(TRAINING_DIR.parent))

from backend.app import rag, status
from test_questions import QUESTIONS
from tracer import Tracer, not_json

SETS = ["random", "generated", "handwritten", "lookup", "multi", "oos", "bail"]
REFUSALS = (status.NO_MATCH, status.OUT_OF_CORPUS, status.NEEDS_CLARIFICATION)
ANSWERS = (status.ANSWERED, status.PARTIAL)


def read(name):
    with open(TRAINING_DIR / "data" / name, "r", encoding="utf-8") as f:
        return json.load(f)


def load_sets():
    """Each question has the accepted sections (empty means it should refuse)."""
    new = read("phase1_questions.json")
    return {
        "random": read("random_questions.json"),
        "generated": [
            {"question": q["question"], "correct": [f"{q['act']} {q['number']}"]}
            for q in read("everyday_val.json")
        ],
        "handwritten": [
            {"question": q, "correct": [" ".join(e)] if e else []}
            for q, e in QUESTIONS
        ],
        "lookup": new["lookup"],
        "multi": [
            {"question": q["question"], "correct": q["required"], "all": True}
            for q in new["multi"]
        ],
        "oos": [{"question": q, "correct": []} for q in new["out_of_scope"]],
        "bail": new["bail"],
    }


def set_files(names):
    files = {
        "random": "data/random_questions.json",
        "generated": "data/everyday_val.json",
        "handwritten": "test_questions.py",
    }
    return {
        name: TRAINING_DIR / files.get(name, "data/phase1_questions.json")
        for name in names
    }


def load_file(path, final=False):
    """
    Questions in the form of training/eval_data (see its README), as the form
    used here. A sealed test file is only read for the final measurement, and
    only if it still matches its seal.
    """
    path = Path(path)
    content = path.read_bytes()
    data = json.loads(content)
    if data.get("sealed"):
        if not final:
            raise SystemExit(
                f"{path.name} is the sealed test set. Use dev.json while choosing "
                "settings, and --final for the one final measurement"
            )
        seal = path.with_suffix(".sha256").read_text(encoding="utf-8").split()[0]
        if hashlib.sha256(content).hexdigest() != seal:
            raise SystemExit(f"{path.name} changed after it was sealed")
    items = []
    for q in data["questions"]:
        required = q["required_sections"]
        correct = required + q.get("acceptable_alternatives", [])
        items.append(
            {
                "id": q["id"],
                "question": q["question"],
                "category": q["category"],
                "correct": correct,
                "required": required,
                "all": len(required) > 1,
            }
        )
    return items


async def answer(tracer, item):
    row = await tracer.answer(item["question"])
    extra = {k: v for k, v in item.items() if k != "question"}
    return {**extra, "all": item.get("all", False), **row}


def searched_candidates(row):
    """
    The candidates the model was last given for the whole question. None if the
    question was not searched (a section looked up by number).
    """
    lists = [
        e["candidates"]
        for e in row["trace"]
        if e["type"] == "choice" and e["question"] == row["question"]
    ]
    if lists:
        return lists[-1]
    # A search that found nothing close enough has no choice step
    if any(e["type"] == "search" for e in row["trace"]):
        return []
    return None


def all_candidates(row):
    """Every section the model was shown, for any part of the question."""
    return {
        name
        for e in row["trace"]
        if e["type"] == "choice"
        for name in e["candidates"]
    }


def law_ranking(row):
    """The app's own search for the whole question, without table entries."""
    for event in row["trace"]:
        if event["type"] == "search" and event["query"] == row["question"]:
            found = []
            for result in event["results"]:
                name = result["section"]
                if "First Schedule" not in name and name not in found:
                    found.append(name)
            return found
    return None


def ranking_scores(pairs):
    """pairs: (ranking, correct sections) for each searched question."""
    result = {"questions": len(pairs)}
    for k in (1, 5, 10):
        result[f"recall@{k}"] = sum(bool(set(r[:k]) & set(c)) for r, c in pairs)
    reciprocal = [
        next((1 / (i + 1) for i, name in enumerate(r) if name in c), 0)
        for r, c in pairs
    ]
    result["mrr"] = round(sum(reciprocal) / len(pairs), 4) if pairs else None
    return result


def percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def scores(rows):
    """
    Counts, each with its own denominator. Legal correctness is not among them:
    only a qualified person can judge that.
    """
    answerable = [r for r in rows if r["correct"]]
    others = [r for r in rows if not r["correct"]]
    failed = (status.SYSTEM_ERROR, status.MODEL_UNAVAILABLE)

    def first_correct(r):
        return bool(r["chosen"]) and r["chosen"][0] in r["correct"]

    retrieval = {}
    rankings = (("law search", law_ranking), ("candidates", searched_candidates))
    for label, ranking in rankings:
        pairs = [(ranking(r), r["correct"]) for r in answerable]
        retrieval[label] = ranking_scores([p for p in pairs if p[0] is not None])

    # The model's own step: only questions where a right section was shown to it
    shown = [
        r for r in answerable
        if r["status"] not in failed
        and set(searched_candidates(r) or []) & set(r["correct"])
    ]  # fmt: skip
    multi = [r for r in answerable if r["all"]]
    model_calls = [e for r in rows for e in r["trace"] if e["type"] == "model"]
    seconds = [r["seconds"] for r in rows]
    result = {
        "questions": len(rows),
        "answerable": len(answerable),
        "should refuse": len(others),
        "retrieval": retrieval,
        "selection when a right section was shown": {
            "questions": len(shown),
            "first chosen is right": sum(map(first_correct, shown)),
        },
        "end to end": {
            "first chosen is right": sum(map(first_correct, answerable)),
            "a right section listed": sum(
                bool(set(r["chosen"]) & set(r["correct"])) for r in answerable
            ),
            "wrongly refused": sum(r["status"] in REFUSALS for r in answerable),
            "failed": sum(r["status"] in failed for r in answerable),
        },
        "refusal": {
            "correctly refused": sum(r["status"] in REFUSALS for r in others),
            "falsely accepted": sum(r["status"] in ANSWERS for r in others),
            "failed": sum(r["status"] in failed for r in others),
        },
        "failures": {
            "model calls": len(model_calls),
            "model calls that raised": sum("error" in e for e in model_calls),
            "replies that were not JSON": sum(map(not_json, model_calls)),
            "questions: unreadable reply": sum(
                r["error"] == rag.UNREADABLE_ERROR for r in rows
            ),
            "questions: other system error": sum(
                r["status"] == status.SYSTEM_ERROR
                and r["error"] != rag.UNREADABLE_ERROR
                for r in rows
            ),
            "questions: model unavailable": sum(
                r["status"] == status.MODEL_UNAVAILABLE for r in rows
            ),
            "parts not checked": sum(len(r["failed_parts"]) for r in rows),
        },
        "legal correctness": "not measured (needs a qualified reviewer)",
    }
    if multi:
        required = [(r, set(r.get("required", r["correct"]))) for r in multi]
        result["several sections needed"] = {
            "questions": len(multi),
            "all shown to the model": sum(
                need <= all_candidates(r) for r, need in required
            ),
            "all chosen": sum(need <= set(r["chosen"]) for r, need in required),
        }
    if seconds:
        result["seconds"] = {
            "mean": round(sum(seconds) / len(seconds), 1),
            "p95": round(percentile(seconds, 0.95), 1),
        }
    return result


def differences(rows, earlier):
    """Questions whose result changed from an earlier run."""
    before = {r["question"]: r for r in earlier}
    changed = []
    for r in rows:
        old = before.get(r["question"])
        if old is None:
            continue
        what = [
            name
            for name, now, then in (
                ("status", r["status"], old["status"]),
                ("chosen", r["chosen"], old["chosen"]),
                ("candidates", searched_candidates(r), searched_candidates(old)),
            )
            if now != then
        ]
        if what:
            changed.append((r["question"], what))
    return changed


def save(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)


async def run(args):
    # Imported here because it loads the search system's settings
    import manifest

    if rag.ANSWER_MODE != "choose":
        raise SystemExit("Set ANSWER_MODE=choose to evaluate")
    folder = OUTPUT_DIR / args.name
    if folder.exists():
        raise SystemExit(f"{folder} already exists. Choose another --name")

    if args.file:
        sets = {Path(args.file).stem: load_file(args.file, args.final)}
        files = {Path(args.file).stem: Path(args.file)}
    else:
        sets = {name: load_sets()[name] for name in args.sets}
        files = set_files(args.sets)

    with contextlib.redirect_stdout(io.StringIO()):
        system = rag.LegalRAG()
    folder.mkdir(parents=True)
    save(folder / "manifest.json", manifest.build(system, files))

    results = {}
    async with rag.new_client() as client:
        with Tracer(system, client) as tracer:
            # The first request loads the model, which would distort the times
            await tracer.answer("What is theft?")
            for name, items in sets.items():
                results[name] = []
                for item in items:
                    results[name].append(await answer(tracer, item))
                    save(folder / "results.json", results)
                print(f"done: {name}", flush=True)

    measured = {name: scores(rows) for name, rows in results.items()}
    everything = [r for rows in results.values() for r in rows]
    measured["all sets together"] = scores(everything)
    for category in sorted({r["category"] for r in everything if "category" in r}):
        rows = [r for r in everything if r.get("category") == category]
        measured[f"category: {category}"] = scores(rows)
    save(folder / "scores.json", measured)
    print(json.dumps(measured, indent=2))
    print(f"\nSaved in {folder}")

    if args.compare:
        with open(OUTPUT_DIR / args.compare / "results.json", encoding="utf-8") as f:
            earlier = json.load(f)
        for name, rows in results.items():
            changed = differences(rows, earlier.get(name, []))
            print(f"{name}: {len(changed)} questions differ from {args.compare}")
            for question, what in changed:
                print(f"  {', '.join(what)}: {question}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True, help="folder for this run")
    parser.add_argument("--compare", help="name of an earlier run")
    parser.add_argument("--sets", nargs="+", default=SETS, choices=SETS)
    parser.add_argument("--file", help="a question file instead of the sets")
    parser.add_argument(
        "--final", action="store_true", help="allow the sealed test set"
    )
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
