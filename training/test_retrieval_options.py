"""
Compares ways of making the candidate list, as set out in
reports/M6_decision_rule.md.

    python training/test_retrieval_options.py search    # candidate lists, no model
    python training/test_retrieval_options.py choose    # the model chooses (hours)
    python training/test_retrieval_options.py report

"choose" can be stopped and started again: finished questions are kept. Results
are in training/outputs/runs/m6. It never reads the sealed test set.
"""

import argparse
import asyncio
import contextlib
import io
import json
import math
import random
import sys
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = TRAINING_DIR / "outputs" / "runs" / "m6"
sys.path.append(str(TRAINING_DIR.parent))

import manifest
from evaluate_app import load_sets, ranking_scores, read, save
from evaluate_search import Search, dev_questions, names

from backend.app import choose, rag
from backend.app.retrieval import Reranker

DEV = ["dev", "dev unseen", "oos dev"]
REPORTED = ["random", "generated"]
MODEL_VARIANTS = [
    "dense_rerank", "law_only", "app", "law9_ex1", "law8_ex2", "app_in_law_order",
    "law_shuffled_1", "law_shuffled_2", "law_shuffled_3",
]  # fmt: skip
REPEATED = ["law_only", "app"]
# Variants that are only measured as search, without the model
SEARCH_ONLY = [
    "dense", "hybrid_0.0", "hybrid_0.1", "hybrid_0.2",
    "examples_0.5", "examples_0.3", "examples_0.1",
]  # fmt: skip


def question_sets():
    sets = load_sets()
    outside = read("oos_dev_questions.json")["questions"]
    return {
        "dev": dev_questions(),
        "dev unseen": dev_questions(),
        "oos dev": [{"question": q, "correct": []} for q in outside],
        "random": sets["random"],
        "generated": sets["generated"],
    }


def key_names(keys):
    return [f"{act} {number}" for act, number in keys]


def as_keys(found):
    return [tuple(name.split(" ", 1)) for name in found]


def weighted(law, examples, weight):
    """choose.find_candidates with another weight for the examples."""
    usual = choose.EXAMPLE_WEIGHT
    choose.EXAMPLE_WEIGHT = weight
    try:
        ranked = choose.combine(law, examples)
    finally:
        choose.EXAMPLE_WEIGHT = usual
    kept = set(law[: choose.LAW_PLACES])
    others = [key for key in ranked if key not in kept]
    kept.update(others[: choose.CANDIDATES - len(kept)])
    return [key for key in ranked if key in kept]


def law_then_examples(law, examples, places):
    """The law search's first ones in its order, then examples it did not find."""
    found = law[: choose.CANDIDATES - places]
    for key in examples + law:
        if len(found) == choose.CANDIDATES:
            break
        if key not in found:
            found.append(key)
    return found


def other_searches(system, question):
    """Embedding search and mixtures with keyword search, with or without rerank."""
    ensemble = system.search.base_retriever
    meaning_search = ensemble.retrievers[0]
    rerank = system.search.base_compressor
    assert isinstance(rerank, Reranker)
    meaning = meaning_search.invoke(question)
    found = {"dense": names([d.metadata for d in meaning])}
    found["dense_rerank"] = names(
        [d.metadata for d in rerank.compress_documents(meaning, question)]
    )
    usual = ensemble.weights
    for weight in (0.0, 0.1, 0.2):
        ensemble.weights = [1 - weight, weight]
        documents = ensemble.invoke(question)
        found[f"hybrid_{weight}"] = names([d.metadata for d in documents])
    ensemble.weights = usual
    return found


def candidate_lists(system, item, hidden):
    question = item["question"]
    law = choose.law_search(system.retrieve, question, rag.MIN_RELEVANCE)
    law = [key for key in law if key in system.sections]
    if not law:
        # The gate refuses the question, so every variant gets nothing
        return {name: [] for name in MODEL_VARIANTS + SEARCH_ONLY}

    examples = [
        key
        for key in system.examples.search(question, count=30 + len(hidden))
        if key not in hidden and key in system.sections
    ][:30]
    lists = {
        "law_only": law,
        "app": weighted(law, examples, choose.EXAMPLE_WEIGHT),
        "law9_ex1": law_then_examples(law, examples, 1),
        "law8_ex2": law_then_examples(law, examples, 2),
    }
    for weight in (0.5, 0.3, 0.1):
        lists[f"examples_{weight}"] = weighted(law, examples, weight)
    in_app = set(lists["app"])
    lists["app_in_law_order"] = [key for key in law if key in in_app] + [
        key for key in lists["app"] if key not in law
    ]
    for seed in (1, 2, 3):
        shuffled = law[: choose.CANDIDATES]
        random.Random(f"{seed} {question}").shuffle(shuffled)
        lists[f"law_shuffled_{seed}"] = shuffled

    found = {name: key_names(keys) for name, keys in lists.items()}
    for name, ranking in other_searches(system, question).items():
        ranking = as_keys(ranking)
        found[name] = key_names([k for k in ranking if k in system.sections])
    return {name: ranking[: choose.CANDIDATES] for name, ranking in found.items()}


def search(args):
    with contextlib.redirect_stdout(io.StringIO()):
        system = Search().rag
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    files = {"dev": TRAINING_DIR / "data" / "plain_questions.json"}
    save(OUTPUT_DIR / "manifest.json", manifest.build(system, files))

    results = {}
    for name, questions in question_sets().items():
        rows = []
        for item in questions:
            hidden = []
            if name == "dev unseen":
                hidden = as_keys(item["correct"])
            lists = candidate_lists(system, item, hidden)
            if name != "dev unseen" and lists["app"]:
                # The variant "app" must be exactly what the app would use
                real = choose.find_candidates(
                    item["question"], system.retrieve, system.examples,
                    system.sections, rag.MIN_RELEVANCE,
                )  # fmt: skip
                assert lists["app"] == key_names(real), item["question"]
            rows.append({**item, "lists": lists})
        results[name] = rows
        print(f"searched: {name} ({len(rows)})", flush=True)
    save(OUTPUT_DIR / "candidates.json", results)


def load_candidates():
    with open(OUTPUT_DIR / "candidates.json", encoding="utf-8") as f:
        return json.load(f)


def load_choices():
    path = OUTPUT_DIR / "choices.jsonl"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return {(r["variant"], r["repeat"], r["set"], r["question"]): r for r in rows}


async def choose_all(args):
    results = load_candidates()
    done = load_choices()
    with contextlib.redirect_stdout(io.StringIO()):
        sections = rag.staged.load_sections()
    runs = [(variant, 1) for variant in MODEL_VARIANTS]
    runs += [(variant, 2) for variant in REPEATED]
    async with rag.new_client() as client:
        with open(OUTPUT_DIR / "choices.jsonl", "a", encoding="utf-8") as out:
            for variant, repeat in runs:
                for name in DEV + REPORTED:
                    for item in results[name]:
                        if (variant, repeat, name, item["question"]) in done:
                            continue
                        row = {
                            "variant": variant,
                            "repeat": repeat,
                            "set": name,
                            "question": item["question"],
                        }
                        candidates = as_keys(item["lists"][variant])
                        try:
                            chosen = await choose.pick(
                                client, rag.CHOOSE_MODEL, item["question"],
                                candidates, sections,
                            )  # fmt: skip
                            row["chosen"] = key_names(chosen)
                        except choose.UnreadableReply:
                            row["failed"] = "unreadable reply"
                        except rag.UNAVAILABLE:
                            raise SystemExit("The model cannot be reached")
                        except rag.OpenAIError as e:
                            row["failed"] = type(e).__name__
                        out.write(json.dumps(row, ensure_ascii=False) + "\n")
                        out.flush()
                print(f"chosen: {variant} run {repeat}", flush=True)


def mcnemar(first, second):
    """
    first and second: right or wrong for the same questions. Returns (only first
    right, only second right, exact two-sided p).
    """
    only_first = sum(a and not b for a, b in zip(first, second))
    only_second = sum(b and not a for a, b in zip(first, second))
    n = only_first + only_second
    tail = sum(math.comb(n, i) for i in range(min(only_first, only_second) + 1))
    return only_first, only_second, min(1.0, 2 * tail / 2**n)


def right(row, item):
    return bool(row.get("chosen")) and row["chosen"][0] in item["correct"]


def report(args):
    results = load_candidates()
    choices = load_choices()
    lines = ["# M6 measurements", "", "## Search only (no model)", ""]
    lines.append("Right section among the candidates. MRR over ten candidates.")
    variants = sorted(MODEL_VARIANTS + SEARCH_ONLY)
    for name in ["dev", "dev unseen"] + REPORTED:
        rows = [r for r in results[name] if r["correct"]]
        lines += ["", f"### {name} ({len(rows)} answerable)", ""]
        lines += ["| Variant | @1 | @5 | @10 | MRR |", "|---|---|---|---|---|"]
        for v in variants:
            s = ranking_scores([(r["lists"][v], r["correct"]) for r in rows])
            lines.append(
                f"| {v} | {s['recall@1']} | {s['recall@5']} | {s['recall@10']} "
                f"| {s['mrr']} |"
            )

    runs = [(v, 1) for v in MODEL_VARIANTS] + [(v, 2) for v in REPEATED]
    complete = [
        (v, n)
        for v, n in runs
        if all(
            (v, n, name, item["question"]) in choices
            for name in DEV + REPORTED
            for item in results[name]
        )
    ]
    lines += ["", "## The model's choice", ""]
    lines.append(
        f"Finished runs: {len(complete)} of {len(runs)}. A failed call counts as "
        "wrong and is also listed."
    )
    for name in DEV + REPORTED:
        questions = results[name]
        answerable = [r for r in questions if r["correct"]]
        lines += ["", f"### {name}", ""]
        if not answerable:
            lines += [
                f"{len(questions)} questions that should be refused.",
                "",
                "| Variant | run | accepted | failed |",
                "|---|---|---|---|",
            ]
            for v, n in complete:
                got = [choices[(v, n, name, q["question"])] for q in questions]
                lines.append(
                    f"| {v} | {n} | {sum(bool(r.get('chosen')) for r in got)} "
                    f"| {sum('failed' in r for r in got)} |"
                )
            continue
        lines += [
            f"{len(answerable)} answerable. 'Shown' means a right section was among "
            "the candidates.",
            "",
            "| Variant | run | first right | shown | right when shown | refused "
            "| failed | only this / only app right | p |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        base = None
        if ("app", 1) in complete:
            base = [
                right(choices[("app", 1, name, q["question"])], q) for q in answerable
            ]
        for v, n in complete:
            got = [choices[(v, n, name, q["question"])] for q in answerable]
            marks = [right(r, q) for r, q in zip(got, answerable)]
            shown = [bool(set(q["lists"][v]) & set(q["correct"])) for q in answerable]
            paired = ("", "")
            if base is not None:
                more, fewer, p = mcnemar(marks, base)
                paired = (f"{more} / {fewer}", f"{p:.3f}")
            lines.append(
                f"| {v} | {n} | {sum(marks)} | {sum(shown)} "
                f"| {sum(m and s for m, s in zip(marks, shown))} "
                f"| {sum(r.get('chosen') == [] for r in got)} "
                f"| {sum('failed' in r for r in got)} | {paired[0]} | {paired[1]} |"
            )

    lines += ["", "## Dev and dev unseen together, against `app`", ""]
    lines += ["| Variant | first right | only this / only app | p |"]
    lines += ["|---|---|---|---|"]
    both = [(name, q) for name in ["dev", "dev unseen"] for q in results[name]]
    if ("app", 1) in complete:
        base = [right(choices[("app", 1, n, q["question"])], q) for n, q in both]
        for v, n in complete:
            marks = [right(choices[(v, n, s, q["question"])], q) for s, q in both]
            more, fewer, p = mcnemar(marks, base)
            counts = f"{sum(marks)} | {more} / {fewer} | {p:.4f}"
            lines.append(f"| {v} (run {n}) | {counts} |")

    lines += ["", "## Same question, same candidates, second run", ""]
    for v in REPEATED:
        if (v, 1) in complete and (v, 2) in complete:
            keys = [
                (name, q["question"]) for name in DEV + REPORTED for q in results[name]
            ]
            different = sum(
                choices[(v, 1, *k)].get("chosen") != choices[(v, 2, *k)].get("chosen")
                for k in keys
            )
            lines.append(f"- {v}: {different} of {len(keys)} choices differed")
    path = OUTPUT_DIR / "report.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nSaved in {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["search", "choose", "report"])
    args = parser.parse_args()
    if args.step == "choose":
        asyncio.run(choose_all(args))
    else:
        {"search": search, "report": report}[args.step](args)


if __name__ == "__main__":
    main()
