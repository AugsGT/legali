"""
The tools for the human-written evaluation set. The questions used here are only
test data for the tools. They are not part of any evaluation set.
"""

import json
import sys
from pathlib import Path

import pytest

from backend.app import staged

sys.path.append(str(Path(__file__).resolve().parent.parent.parent / "training"))

import eval_dataset as tool  # noqa: E402
import evaluate_app  # noqa: E402

sections = staged.load_sections()


def question(number, text, category="single"):
    return {
        "id": f"T{number:03}",
        "question": text,
        "category": category,
        "author": "tool test",
        "date": "2026-01-01",
    }


def key(item, **changes):
    row = {column: "" for column in tool.KEY_COLUMNS}
    row.update(
        question_id=item["id"],
        question=item["question"],
        category=item["category"],
        should="answer",
        required_sections="bns 303",
        reviewer="tool test",
        reviewer_qualification="none",
        date="2026-01-02",
        corpus_hash="hash",
    )
    return {**row, **changes}


def test_copies_of_known_questions_are_found():
    known = {"What is the punishment for theft?": "some file"}
    rows = [question(1, "what is the punishment for THEFT")]
    assert "some file" in tool.question_problems(rows, known)[0]
    rows = [question(1, "A landlord changed the locks while I was away")]
    assert tool.question_problems(rows, known) == []


def test_repeats_and_bad_rows_are_found():
    rows = [
        question(1, "A landlord changed the locks while I was away"),
        question(1, "The landlord changed the locks while I was away", "other"),
    ]
    found = " ".join(tool.question_problems(rows, {}))
    for words in ("used twice", "unknown category", "nearly the same"):
        assert words in found


def test_known_questions_include_the_example_questions():
    known = tool.known_questions()
    assert "everyday_train.json" in known.values()
    assert "plain_questions.json" in known.values()
    assert len(known) > 1000


@pytest.mark.parametrize(
    "changes, words",
    [
        ({"reviewer": ""}, "reviewer is empty"),
        ({"reviewer_qualification": ""}, "reviewer_qualification is empty"),
        ({"corpus_hash": "old"}, "another corpus"),
        ({"required_sections": "BNS 999"}, "not in the corpus"),
        ({"required_sections": ""}, "required sections"),
        ({"should": "refuse"}, "required sections"),
        ({"should": "maybe"}, "must be one of"),
        ({"question": "changed"}, "changed after"),
    ],
)
def test_unfinished_reviews_are_refused(changes, words):
    item = question(1, "Q")
    found = tool.key_problems([item], [key(item, **changes)], sections, "hash")
    assert words in " ".join(found)


def test_a_finished_review_is_accepted():
    item = question(1, "Q")
    assert tool.key_problems([item], [key(item)], sections, "hash") == []


def test_split_is_fixed_and_by_category():
    rows = [question(n, str(n)) for n in range(100)]
    rows += [question(n, str(n), "oos") for n in range(100, 150)]
    places = tool.split(rows)
    assert places == tool.split(list(reversed(rows)))
    assert sum(places[r["id"]] == "dev" for r in rows[:100]) == 40
    assert sum(places[r["id"]] == "dev" for r in rows[100:]) == 20


def test_sealed_set_needs_the_final_flag_and_an_unchanged_file(tmp_path):
    rows = [question(n, str(n)) for n in range(10)]
    keys = [key(row) for row in rows]
    data = tool.dataset(rows, keys, sections, "test", "hash")
    assert data["sealed"] and len(data["questions"]) == 6
    path = tmp_path / "test.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    seal = tool.hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path / "test.sha256").write_text(f"{seal}  test.json\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="sealed"):
        evaluate_app.load_file(path)
    loaded = evaluate_app.load_file(path, final=True)
    assert loaded[0]["correct"] == ["BNS 303"]
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    with pytest.raises(SystemExit, match="changed"):
        evaluate_app.load_file(path, final=True)


def test_review_sheets_are_never_overwritten(tmp_path):
    path = tmp_path / "key.csv"
    tool.write_csv(path, ["a"], [{"a": "1"}])
    with pytest.raises(SystemExit):
        tool.write_csv(path, ["a"], [])


def test_answer_sheet_includes_refusals_and_failures():
    base = {"question": "q", "answer": "", "error": "", "explained": []}
    results = {
        "dev": [
            {
                **base,
                "id": "T1",
                "status": "partial",
                "chosen": ["BNS 303", "BNS 304"],
                "explained": ["BNS 303"],
            },
            {**base, "id": "T2", "status": "no_match", "chosen": [], "answer": "no"},
            {**base, "id": "T3", "status": "system_error", "chosen": [], "error": "x"},
        ]
    }
    rows = tool.answer_rows(results, "run", sections)
    assert [r["question_id"] for r in rows] == ["T1", "T1", "T2", "T3"]
    assert rows[0]["statute_text"] == sections[("BNS", "303")]["text"]
    assert rows[1]["role"] == "title only" and rows[1]["statute_text"] == ""
    assert rows[3]["statute_text"] == "x"
    assert all(r["section_verdict"] == "" and r["reviewer"] == "" for r in rows)
