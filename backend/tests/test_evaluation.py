"""
The evaluation records what the app did, and each measurement has its own
meaning. Stand-ins replace the search and the language model.
"""

import asyncio
import sys
from pathlib import Path

from backend.app import choose, status

sys.path.append(str(Path(__file__).resolve().parent.parent.parent / "training"))

import evaluate_app  # noqa: E402
from tracer import Tracer  # noqa: E402

from backend.tests.test_phase1 import FakeModel, NoExamples  # noqa: E402
from backend.tests.test_phase3 import FakeRAG  # noqa: E402
from backend.app import rag, staged  # noqa: E402

sections = staged.load_sections()


class CountingSearch:
    def __init__(self):
        self.calls = []

    def __call__(self, question, top_k=10):
        self.calls.append(question)
        metas = [
            {"act": "BNS", "section_number": n, "score": s}
            for n, s in (("303", 5.0), ("329", 2.0))
        ]
        return {
            "ids": [["BNS-303", "BNS-329"]],
            "metadatas": [metas],
            "best_score": 5.0,
        }


def system(folder, search):
    found = FakeRAG(folder)
    found.pipeline = lambda query, client, top_k: rag.LegalRAG.chosen_events(
        found, query, client
    )
    found.retrieve = search
    found.examples = NoExamples()
    found.sections = sections
    return found


def ask(tmp_path, model, question="someone took my bag"):
    search = CountingSearch()
    app = system(tmp_path, search)
    pick = choose.pick

    async def run():
        with Tracer(app, model) as tracer:
            return await tracer.answer(question)

    row = asyncio.run(run())
    # Everything is put back as it was
    assert choose.pick is pick and app.retrieve is search
    return row, search


def test_records_the_real_search_candidates_prompt_and_choice(tmp_path):
    model = FakeModel({"best": 2})
    row, search = ask(tmp_path, model)
    # The search ran once: nothing was searched again to build the record
    assert len(search.calls) == 1
    kinds = [event["type"] for event in row["trace"]]
    assert kinds == ["search", "examples", "choice", "model"]
    found, _, choice, call = row["trace"]
    assert [r["score"] for r in found["results"]] == [5.0, 2.0]
    assert choice["candidates"] == ["BNS 303", "BNS 329"]
    assert choice["chosen"] == ["BNS 329"]
    assert call["messages"][0]["content"] == model.prompts[0]
    assert call["reply"] == '{"best": 2}'
    assert row["chosen"] == ["BNS 329"] and row["status"] == status.ANSWERED
    assert sections[("BNS", "329")]["text"] in row["answer"]


def test_records_a_failure_as_a_failure(tmp_path):
    row, _ = ask(tmp_path, FakeModel("x", "x"))
    assert row["status"] == status.SYSTEM_ERROR
    assert row["error"] == rag.UNREADABLE_ERROR
    assert row["chosen"] == []
    choice = [e for e in row["trace"] if e["type"] == "choice"][0]
    assert choice["error"] == "UnreadableReply"


def row(correct, candidates, chosen, state, **extra):
    question = extra.pop("question", "q")
    trace = []
    if candidates is not None:
        trace = [{"type": "choice", "question": question, "candidates": candidates}]
    return {
        "question": question,
        "correct": correct,
        "all": False,
        "chosen": chosen,
        "status": state,
        "error": "",
        "failed_parts": [],
        "seconds": 1.0,
        "trace": trace,
        **extra,
    }


def test_scores_keep_the_measurements_apart():
    rows = [
        # right section shown second, and chosen
        row(["A 1"], ["A 2", "A 1"], ["A 1"], status.ANSWERED),
        # shown, but the model chose another one
        row(["A 3"], ["A 3", "A 4"], ["A 4"], status.ANSWERED),
        # never shown: a search miss, not the model's mistake
        row(["A 5"], ["A 6"], ["A 6"], status.ANSWERED),
        # an error is not a refusal
        row(["A 7"], ["A 7"], [], status.SYSTEM_ERROR),
        # should be refused
        row([], ["A 1"], [], status.NO_MATCH),
        row([], ["A 1"], ["A 1"], status.ANSWERED),
        row([], ["A 1"], [], status.SYSTEM_ERROR),
    ]
    result = evaluate_app.scores(rows)
    found = result["retrieval"]["candidates"]
    assert (found["recall@1"], found["recall@5"], found["mrr"]) == (2, 3, 0.625)
    assert result["selection when a right section was shown"] == {
        "questions": 2,
        "first chosen is right": 1,
    }
    assert result["end to end"] == {
        "first chosen is right": 1,
        "a right section listed": 1,
        "wrongly refused": 0,
        "failed": 1,
    }
    assert result["refusal"] == {
        "correctly refused": 1,
        "falsely accepted": 1,
        "failed": 1,
    }


def test_several_sections_are_only_complete_with_all_of_them():
    both = {"all": True, "required": ["A 1", "A 2"]}
    rows = [
        row(["A 1", "A 2"], ["A 1", "A 2"], ["A 1", "A 2"], "partial", **both),
        row(["A 1", "A 2"], ["A 1", "A 2"], ["A 1"], "answered", **both),
    ]
    result = evaluate_app.scores(rows)["several sections needed"]
    assert result == {"questions": 2, "all shown to the model": 2, "all chosen": 1}


def test_looked_up_questions_are_not_counted_as_search():
    result = evaluate_app.scores([row(["A 1"], None, ["A 1"], status.ANSWERED)])
    assert result["retrieval"]["candidates"]["questions"] == 0


def test_changes_between_runs_are_listed():
    first = [row(["A 1"], ["A 1"], ["A 1"], "answered")]
    second = [row(["A 1"], ["A 1"], [], "no_match")]
    assert evaluate_app.differences(first, first) == []
    assert evaluate_app.differences(second, first) == [("q", ["status", "chosen"])]
