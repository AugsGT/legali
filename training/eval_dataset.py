"""
Tools for the evaluation set that people write and a legal reviewer answers.
training/eval_data/README.md describes the whole workflow. No question or answer
is made by this script or by any model.

    python training/eval_dataset.py check training/eval_data/questions.csv
    python training/eval_dataset.py key-sheet training/eval_data/questions.csv
    python training/eval_dataset.py build training/eval_data/questions.csv \
        training/eval_data/key_review.csv
    python training/eval_dataset.py answer-sheet pilot_dev
"""

import argparse
import csv
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
DATA_DIR = TRAINING_DIR / "data"
EVAL_DIR = TRAINING_DIR / "eval_data"
RUNS_DIR = TRAINING_DIR / "outputs" / "runs"
sys.path.append(str(TRAINING_DIR.parent))

from backend.app import choose, staged

# The planned size of each category: 340 questions. A pilot may be about 150.
CATEGORIES = {
    "single": 120,
    "paraphrase": 60,
    "confusable": 30,
    "multi": 30,
    "exceptions": 30,
    "oos": 50,
    "ambiguous": 20,
}
DEV_SHARE = 0.4  # the rest is the sealed test set

QUESTION_COLUMNS = ["id", "question", "category", "author", "date"]
KEY_COLUMNS = [
    "question_id", "question", "category", "answerable", "required_sections",
    "acceptable_alternatives", "should", "conditions_that_matter", "confidence",
    "comment", "reviewer", "reviewer_qualification", "date", "corpus_hash",
]  # fmt: skip
SHOULD = ("answer", "refuse", "clarify")
ANSWER_COLUMNS = [
    "question_id", "run_id", "question", "status_shown", "section", "role",
    "statute_text", "explanation_text", "section_verdict", "missing_sections",
    "statute_text_matches_official", "explanation_verdict",
    "conditions_preserved", "exceptions_preserved", "penalties_preserved",
    "modality_preserved", "error_quote", "correct_reading", "refusal_verdict",
    "harm_if_relied_on", "reviewer", "date",
]  # fmt: skip

# A new question this close to one the app learned from would test memory
WORD_OVERLAP = 0.7
LETTER_OVERLAP = 0.85


def read_csv(path, columns):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in columns if c not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"{path} lacks the columns: {', '.join(missing)}")
        return [
            {k: (v or "").strip() for k, v in row.items() if k} for row in reader
        ]


def write_csv(path, columns, rows):
    path = Path(path)
    if path.exists():
        raise SystemExit(f"{path} already exists. It may hold someone's work")
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def plain(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def known_questions():
    """
    Questions already used to build or tune the app: the example questions it
    searches, and every earlier question set. Maps each to its file.
    """

    def read(name):
        with open(DATA_DIR / name, "r", encoding="utf-8") as f:
            return json.load(f)

    found = {}
    for item in read("everyday_train.json"):
        found[item["question"]] = "everyday_train.json"
    for problem in read("plain_questions.json"):
        for question in problem["train"] + problem["test"]:
            found[question] = "plain_questions.json"
    for name in ("everyday_val.json", "random_questions.json"):
        for item in read(name):
            found[item["question"]] = name
    new = read("phase1_questions.json")
    for name in ("lookup", "multi", "bail"):
        for item in new[name]:
            found[item["question"]] = "phase1_questions.json"
    for question in new["out_of_scope"]:
        found[question] = "phase1_questions.json"
    for name in (
        "oos_dev_questions.json",
        "selection_basic_dev.json",
        "selection_multi_dev.json",
    ):
        for item in read(name)["questions"]:
            question = item if isinstance(item, str) else item["question"]
            found[question] = name
    sys.path.append(str(TRAINING_DIR))
    from test_questions import QUESTIONS

    for question, _ in QUESTIONS:
        found[question] = "test_questions.py"
    return found


def too_close(first, second):
    """Both given as plain() text."""
    if first == second:
        return True
    a, b = set(first.split()), set(second.split())
    if a and b and len(a & b) / len(a | b) >= WORD_OVERLAP:
        return True
    matcher = difflib.SequenceMatcher(None, first, second, autojunk=False)
    # The quick checks are upper limits, so most pairs are ruled out cheaply
    return (
        matcher.real_quick_ratio() >= LETTER_OVERLAP
        and matcher.quick_ratio() >= LETTER_OVERLAP
        and matcher.ratio() >= LETTER_OVERLAP
    )


def question_problems(rows, known):
    problems = []
    seen_ids, seen = set(), []
    known = [(plain(question), question, source) for question, source in known.items()]
    for number, row in enumerate(rows, start=2):
        label = f"line {number} ({row['id'] or 'no id'})"
        if not row["id"] or row["id"] in seen_ids:
            problems.append(f"{label}: the id is empty or used twice")
        seen_ids.add(row["id"])
        if row["category"] not in CATEGORIES:
            problems.append(f"{label}: unknown category '{row['category']}'")
        if not row["author"]:
            problems.append(f"{label}: say who wrote the question")
        text = plain(row["question"])
        if not text:
            problems.append(f"{label}: the question is empty")
            continue
        for other, other_id in seen:
            if too_close(text, other):
                problems.append(f"{label}: nearly the same as {other_id}")
        seen.append((text, row["id"]))
        for other, original, source in known:
            if too_close(text, other):
                problems.append(f"{label}: too close to “{original}” in {source}")
                break
    return problems


def section_list(text, sections):
    """ "BNS 303; BNS 305" as a list, with the names that are not sections."""
    names = [" ".join(part.split()) for part in re.split(r"[;,]", text)]
    names = [name.upper() for name in names if name]
    unknown = [name for name in names if tuple(name.split(" ", 1)) not in sections]
    return names, unknown


def key_problems(questions, keys, sections, corpus_hash):
    problems = []
    by_id = {row["question_id"]: row for row in keys}
    if len(by_id) != len(keys):
        problems.append("the key sheet has a question twice")
    for question in questions:
        key = by_id.get(question["id"])
        if key is None:
            problems.append(f"{question['id']}: no row in the key sheet")
            continue
        label = question["id"]
        if key["question"] != question["question"]:
            problems.append(f"{label}: the question changed after it was reviewed")
        if key["corpus_hash"] != corpus_hash:
            problems.append(f"{label}: reviewed against another corpus")
        for column in ("reviewer", "reviewer_qualification", "date"):
            if not key[column]:
                problems.append(f"{label}: {column} is empty")
        if key["should"] not in SHOULD:
            problems.append(f"{label}: 'should' must be one of {', '.join(SHOULD)}")
            continue
        required, unknown = section_list(key["required_sections"], sections)
        other, unknown_other = section_list(key["acceptable_alternatives"], sections)
        if unknown or unknown_other:
            problems.append(
                f"{label}: not in the corpus: {', '.join(unknown + unknown_other)}"
            )
        if (key["should"] == "answer") != bool(required):
            problems.append(
                f"{label}: required sections are for 'answer', and only for it"
            )
        if other and key["should"] != "answer":
            problems.append(f"{label}: alternatives are only for 'answer'")
    return problems


def split(questions):
    """
    {id: "dev" or "test"}. Within each category the questions are ordered by a
    hash of their id, and the first DEV_SHARE go to dev. The same ids always give
    the same split, and nobody chooses where a question goes.
    """
    result = {}
    for category in CATEGORIES:
        ids = [q["id"] for q in questions if q["category"] == category]
        ids.sort(key=lambda i: hashlib.sha256(i.encode()).hexdigest())
        cut = round(DEV_SHARE * len(ids))
        for position, i in enumerate(ids):
            result[i] = "dev" if position < cut else "test"
    return result


def dataset(questions, keys, sections, part, corpus_hash):
    places = split(questions)
    by_id = {row["question_id"]: row for row in keys}
    chosen = []
    for question in questions:
        if places[question["id"]] != part:
            continue
        key = by_id[question["id"]]
        chosen.append(
            {
                "id": question["id"],
                "question": question["question"],
                "category": question["category"],
                "should": key["should"],
                "required_sections": section_list(
                    key["required_sections"], sections
                )[0],
                "acceptable_alternatives": section_list(
                    key["acceptable_alternatives"], sections
                )[0],
                "author": question["author"],
                "reviewer": key["reviewer"],
                "reviewer_qualification": key["reviewer_qualification"],
            }
        )
    return {"sealed": part == "test", "corpus_hash": corpus_hash, "questions": chosen}


def corpus_hash():
    return hashlib.sha256(staged.CORPUS_FILE.read_bytes()).hexdigest()


def show(problems):
    for problem in problems:
        print(problem)
    if problems:
        raise SystemExit(f"{len(problems)} problems")


def check(args):
    rows = read_csv(args.questions, QUESTION_COLUMNS)
    print(f"{len(rows)} questions")
    for category, planned in CATEGORIES.items():
        count = sum(row["category"] == category for row in rows)
        print(f"  {category:12}{count:>4} of {planned}")
    show(question_problems(rows, known_questions()))
    print("No problems found. This cannot find a question that copies an idea.")


def key_sheet(args):
    """A blank sheet: no system output and no answer made by a model."""
    rows = read_csv(args.questions, QUESTION_COLUMNS)
    show(question_problems(rows, known_questions()))
    current = corpus_hash()
    blank = [
        {
            **{column: "" for column in KEY_COLUMNS},
            "question_id": row["id"],
            "question": row["question"],
            "category": row["category"],
            "corpus_hash": current,
        }
        for row in rows
    ]
    out = args.out or Path(args.questions).with_name("key_review.csv")
    write_csv(out, KEY_COLUMNS, blank)
    print(f"Give {out} to the reviewer")


def build(args):
    questions = read_csv(args.questions, QUESTION_COLUMNS)
    keys = read_csv(args.key, KEY_COLUMNS)
    sections = staged.load_sections()
    current = corpus_hash()
    show(
        question_problems(questions, known_questions())
        + key_problems(questions, keys, sections, current)
    )
    folder = Path(args.questions).parent
    for part in ("dev", "test"):
        path = folder / f"{part}.json"
        if path.exists():
            raise SystemExit(f"{path} already exists. A set is built only once")
    for part in ("dev", "test"):
        data = dataset(questions, keys, sections, part, current)
        path = folder / f"{part}.json"
        path.write_text(
            json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        print(f"{path}: {len(data['questions'])} questions")
    seal = hashlib.sha256((folder / "test.json").read_bytes()).hexdigest()
    (folder / "test.sha256").write_text(f"{seal}  test.json\n", encoding="utf-8")
    print("test.json is sealed: use it only for the final measurement")


def answer_rows(results, run_id, sections):
    """One row for each section shown, and one for each question without any."""
    rows = []
    for group_name, group in results.items():
        for position, item in enumerate(group, start=1):
            explanation = ""
            if choose.SUMMARY_HEADING in item["answer"]:
                explanation = item["answer"]
            shown = item["chosen"] or [""]
            for name in shown:
                row = {column: "" for column in ANSWER_COLUMNS}
                row.update(
                    question_id=item.get("id", f"{group_name}-{position}"),
                    run_id=run_id,
                    question=item["question"],
                    status_shown=item["status"],
                    section=name,
                    explanation_text=explanation,
                )
                if name:
                    explained = name in item["explained"]
                    row["role"] = "text shown" if explained else "title only"
                    if explained:
                        key = tuple(name.split(" ", 1))
                        row["statute_text"] = sections[key]["text"]
                else:
                    row["role"] = "none"
                    row["statute_text"] = item["answer"] or item["error"]
                rows.append(row)
    return rows


def answer_sheet(args):
    folder = RUNS_DIR / args.run_name
    with open(folder / "results.json", "r", encoding="utf-8") as f:
        results = json.load(f)
    rows = answer_rows(results, args.run_name, staged.load_sections())
    out = args.out or folder / "answer_review.csv"
    write_csv(out, ANSWER_COLUMNS, rows)
    print(f"{len(rows)} rows for the reviewer in {out}")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True)
    for name, run in (("check", check), ("key-sheet", key_sheet), ("build", build)):
        command = commands.add_parser(name)
        command.add_argument("questions")
        if name == "build":
            command.add_argument("key")
        if name == "key-sheet":
            command.add_argument("--out")
        command.set_defaults(run=run)
    command = commands.add_parser("answer-sheet")
    command.add_argument("run_name", help="folder name in training/outputs/runs")
    command.add_argument("--out")
    command.set_defaults(run=answer_sheet)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
