"""
Could a score threshold on search results refuse out-of-scope questions without
refusing real ones?

For each question it takes the best score of three signals:
  meaning   similarity of the nearest chunk
  reranker  the best reranker score in the app's search
  example   similarity of the nearest example question

The threshold is set on dev questions, so that no answerable dev question falls
under it, and then tried on the test questions.

Run from the project root:
    python training/test_threshold.py
"""

import contextlib
import io
import json

from evaluate_app import load_sets
from evaluate_search import TRAINING_DIR, Search, dev_questions

from backend.app import choose
from backend.app.rag import MIN_RELEVANCE

SIGNALS = ["meaning", "reranker", "example"]
NEAREST = 15


def scores(search, question):
    rag = search.rag
    vector = rag.embedder.encode(
        [choose.PREFIX + question], normalize_embeddings=True
    )
    found = rag.collection.query(
        query_embeddings=vector.tolist(),
        n_results=NEAREST,
        include=["distances"],
    )
    with contextlib.redirect_stdout(io.StringIO()):
        reranked = rag.retrieve(question, top_k=30)["best_score"]
    asked = rag.examples.model.encode(
        choose.PREFIX + question, normalize_embeddings=True
    )
    return {
        "meaning": 1 - found["distances"][0][0],
        "reranker": reranked,
        "example": float((rag.examples.vectors @ asked).max()),
    }


def report(measured, signal, threshold):
    for name, rows in measured.items():
        real = [s[signal] for s, answerable in rows if answerable]
        outside = [s[signal] for s, answerable in rows if not answerable]
        print(
            f"  {name:5} answerable refused {sum(v < threshold for v in real)} "
            f"of {len(real)}; out of scope refused "
            f"{sum(v < threshold for v in outside)} of {len(outside)}"
        )


def main():
    search = Search()
    with open(TRAINING_DIR / "data" / "oos_dev_questions.json", encoding="utf-8") as f:
        dev_outside = json.load(f)["questions"]
    dev = [(q["question"], True) for q in dev_questions()]
    dev += [(q, False) for q in dev_outside]
    sets = load_sets()
    test = [
        (item["question"], bool(item["correct"]))
        for name in ["random", "generated", "handwritten", "multi", "bail", "oos"]
        for item in sets[name]
    ]

    measured = {
        name: [(scores(search, q), answerable) for q, answerable in questions]
        for name, questions in [("dev", dev), ("test", test)]
    }
    for signal in SIGNALS:
        lowest = min(s[signal] for s, answerable in measured["dev"] if answerable)
        print(f"\n{signal}: lowest answerable dev score {lowest:.4f}")
        report(measured, signal, lowest)
        if signal == "reranker" and MIN_RELEVANCE is not None:
            print(f"{signal}: the app's threshold {MIN_RELEVANCE} (MIN_RELEVANCE)")
            report(measured, signal, MIN_RELEVANCE)


if __name__ == "__main__":
    main()
