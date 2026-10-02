"""
Measures how often the app's search finds the section a question is about.

Run from the project root (after make_questions.py --split val):
    python training/test_search.py
    python training/test_search.py --rewrite llama3.2:3b   (needs Ollama)
"""

import argparse
import asyncio
import contextlib
import io
import json
import sys
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
sys.path.append(str(TRAINING_DIR.parent))

import chromadb
from langchain_community.cross_encoders import HuggingFaceCrossEncoder
from openai import AsyncOpenAI
from sentence_transformers import SentenceTransformer

from backend.app.rag import TOP_K, LegalRAG, analyze_query_for_filters
from make_questions import OLLAMA_URL
from test_questions import QUESTIONS


async def rewrite(question, model):
    """The app's own query rewriting (QUERY_EXPANSION in .env)."""
    async with AsyncOpenAI(base_url=OLLAMA_URL, api_key="local") as client:
        result = await analyze_query_for_filters(question, client, model)
    return str(result.get("expanded_query", question))


def count_found(rag, questions, model=None):
    found = 0
    for question, expected in questions:
        # The search prints debug lines, which would hide the result
        with contextlib.redirect_stdout(io.StringIO()):
            if model:
                question = asyncio.run(rewrite(question, model))
            result = rag.retrieve(question, top_k=TOP_K)
        sections = [
            (meta["act"], str(meta["section_number"]))
            for meta in result["metadatas"][0]
        ]
        found += expected in sections
    return found


def use_embedder(rag, path):
    """Indexes the same chunks with another embedding model, in memory only."""
    stored = rag.collection.get(include=["documents", "metadatas"])
    rag.embedder = SentenceTransformer(path)
    vectors = rag.embedder.encode(
        stored["documents"], normalize_embeddings=True, batch_size=16
    )
    rag.collection = chromadb.EphemeralClient().create_collection(
        "test_search", metadata={"hnsw:space": "cosine"}
    )
    rag.collection.add(
        ids=stored["ids"],
        embeddings=vectors.tolist(),
        documents=stored["documents"],
        metadatas=stored["metadatas"],
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--rewrite", help="Ollama model that rewrites each question before searching"
    )
    parser.add_argument("--embedder", help="folder of a trained embedding model")
    parser.add_argument("--reranker", help="folder of a trained reranker")
    args = parser.parse_args()

    with open(TRAINING_DIR / "data" / "everyday_val.json", "r", encoding="utf-8") as f:
        generated = [
            (item["question"], (item["act"], str(item["number"])))
            for item in json.load(f)
        ]
    handwritten = [(question, expected) for question, expected in QUESTIONS if expected]

    rag = LegalRAG()
    if args.embedder:
        use_embedder(rag, args.embedder)
    if args.reranker:
        rag.reranker = HuggingFaceCrossEncoder(model_name=args.reranker)
    for name, questions in [("generated", generated), ("handwritten", handwritten)]:
        found = count_found(rag, questions, args.rewrite)
        print(
            f"{name}: right section in the top {TOP_K} for "
            f"{found} of {len(questions)} questions"
        )


if __name__ == "__main__":
    main()
