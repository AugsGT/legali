"""
Search with parts switched off, to see what each part adds. No language model.

  meaning          embedding search only
  keywords         BM25 keyword search only
  hybrid           both combined, no reranker
  meaning+rerank   embedding search, then the reranker
  hybrid+rerank    both combined, then the reranker (the app's search)
  ...score only    the same, ordered by the reranker score alone
  +examples        the candidates the choosing model gets (app search and
                   example-question search combined)

"unseen" repeats the dev questions with the right section's example questions
taken away. None of the questions has been reviewed by a lawyer.

Run from the project root:
    python training/test_ablation.py
"""

import json

from evaluate_app import load_sets
from evaluate_search import OUTPUT_DIR, TEST_SETS, Search, dev_questions, names, recall

from backend.app.retrieval import Reranker


def parts(search, question, without):
    compression = search.rag.search
    ensemble = compression.base_retriever
    meaning_search, keyword_search = ensemble.retrievers
    rerank = compression.base_compressor
    assert isinstance(rerank, Reranker)

    def reranked(documents):
        fused = rerank.compress_documents(documents, question)
        by_score = sorted(fused, key=lambda d: d.metadata["score"], reverse=True)
        return (
            names([d.metadata for d in fused]),
            names([d.metadata for d in by_score]),
        )

    meaning = meaning_search.invoke(question)
    row = {
        "meaning": names([d.metadata for d in meaning]),
        "keywords": names([d.metadata for d in keyword_search.invoke(question)]),
    }
    both = ensemble.invoke(question)
    row["hybrid"] = names([d.metadata for d in both])
    row["meaning+rerank"], row["meaning, score only"] = reranked(meaning)
    row["hybrid+rerank"], row["hybrid, score only"] = reranked(both)
    row["+examples"] = search.candidates(question, without)
    return row


def main():
    search = Search()
    sets = load_sets()
    groups = [("dev", dev_questions(), False), ("dev unseen", dev_questions(), True)]
    groups += [(name, sets[name], False) for name in TEST_SETS]

    results = {}
    print("right section in the top 1 / 4 / 10")
    for name, questions, unseen in groups:
        rows = []
        for item in questions:
            without = tuple(item["correct"]) if unseen else ()
            row = parts(search, item["question"], without)
            rows.append({**item, **row})
        results[name] = rows
        answerable = sum(bool(r["correct"]) for r in rows)
        print(f"\n{name} ({answerable} questions)")
        for part in row:
            top, _ = recall(rows, part)
            print(f"  {part:22}{' / '.join(map(str, top))}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_DIR / "ablation.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
