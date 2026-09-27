"""
Measures search alone (no language model), and each part of it separately:

  meaning    the embedding model's search
  keywords   BM25 keyword search
  law        the app's search: both of the above, then the reranker
  examples   search over example questions
  candidates what the choosing model is given

Two kinds of questions:

  dev    plain_questions.json test questions, used to decide settings. "unseen"
         repeats them with the right section's example questions taken away.
  test   the question sets of evaluate_app.py, only used to report results.

Run from the project root:
    python training/evaluate_search.py --name before
    python training/evaluate_search.py --name after --compare before

None of the questions has been reviewed by a lawyer.
"""

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = TRAINING_DIR / "outputs" / "search_eval"
sys.path.append(str(TRAINING_DIR.parent))

from backend.app import choose
from backend.app.rag import COLLECTION_NAME, LegalRAG
from evaluate_app import load_sets

TEST_SETS = ["random", "generated", "handwritten", "multi", "bail"]
DEPTH = 30


def dev_questions():
    with open(TRAINING_DIR / "data" / "plain_questions.json", encoding="utf-8") as f:
        return [
            {"question": q, "correct": [p["section"]] + p["also_ok"]}
            for p in json.load(f)
            for q in p["test"]
        ]


def names(metadatas):
    """Sections in search order, without repeats and table entries."""
    found = []
    for meta in metadatas:
        name = f"{meta['act']} {meta['section_number']}"
        if "First Schedule" not in name and name not in found:
            found.append(name)
    return found


class Search:
    def __init__(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.rag = LegalRAG()

    def meaning(self, question):
        vector = self.rag.embedder.encode(
            [choose.PREFIX + question], normalize_embeddings=True
        )
        found = self.rag.collection.query(
            query_embeddings=vector.tolist(), n_results=DEPTH, include=["metadatas"]
        )
        return names(found["metadatas"][0])

    def keywords(self, question):
        # The keyword half of the app search (retrieval.build_search)
        retriever = self.rag.search.base_retriever.retrievers[1]
        usual, retriever.k = retriever.k, DEPTH
        found = retriever.invoke(question)
        retriever.k = usual
        return names([doc.metadata for doc in found])

    def law(self, question):
        keys = choose.law_search(self.rag.retrieve, question)
        return [f"{act} {number}" for act, number in keys]

    def examples(self, question, without=()):
        """Example search, optionally with no examples for some sections."""
        found = self.rag.examples.search(question, count=DEPTH + len(without))
        found = [f"{act} {number}" for act, number in found]
        return [name for name in found if name not in without]

    def candidates(self, question, without=()):
        """What choose.find_candidates returns."""

        class Examples:
            def search(_, text):
                keys = self.examples(text, without)
                return [tuple(name.split(" ", 1)) for name in keys]

        keys = choose.find_candidates(
            question, self.rag.retrieve, Examples(), self.rag.sections
        )
        return [f"{act} {number}" for act, number in keys]


def recall(rows, part):
    answerable = [r for r in rows if r["correct"]]
    return [
        sum(bool(set(r[part][:k]) & set(r["correct"])) for r in answerable)
        for k in (1, 4, 10)
    ], len(answerable)


def measure(search, questions, unseen=False):
    rows = []
    for item in questions:
        question, correct = item["question"], item["correct"]
        without = tuple(correct) if unseen else ()
        row = {
            "question": question,
            "correct": correct,
            "examples": search.examples(question, without),
            "candidates": search.candidates(question, without),
        }
        if not unseen:
            row["meaning"] = search.meaning(question)
            row["keywords"] = search.keywords(question)
            row["law"] = search.law(question)
        rows.append(row)
    return rows


def show(results, earlier):
    print(f"{'questions':14}{'part':12}{'of':>5}   in top 1 / 4 / 10")
    for name, rows in results.items():
        for part in ["meaning", "keywords", "law", "examples", "candidates"]:
            if part not in rows[0]:
                continue
            now, total = recall(rows, part)
            line = f"{name:14}{part:12}{total:>5}   {' / '.join(map(str, now))}"
            if name in earlier and part in earlier[name][0]:
                before, _ = recall(earlier[name], part)
                line += f"   (was {' / '.join(map(str, before))})"
            print(line)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True, help="name for the saved results")
    parser.add_argument("--compare", help="name of earlier results")
    parser.add_argument("--dev-only", action="store_true")
    args = parser.parse_args()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    earlier = {}
    if args.compare:
        with open(OUTPUT_DIR / f"{args.compare}.json", encoding="utf-8") as f:
            earlier = json.load(f)

    search = Search()
    print(f"Collection: {COLLECTION_NAME} ({search.rag.collection.count()} chunks)")
    results = {
        "dev": measure(search, dev_questions()),
        "dev unseen": measure(search, dev_questions(), unseen=True),
    }
    if not args.dev_only:
        sets = load_sets()
        for name in TEST_SETS:
            results[name] = measure(search, sets[name])

    with open(OUTPUT_DIR / f"{args.name}.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1, ensure_ascii=False)
    show(results, earlier)


if __name__ == "__main__":
    main()
