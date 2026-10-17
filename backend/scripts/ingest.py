"""
Builds the search index from the chunk files in backend/data/final.

The new index is built next to the old one and only takes its name after every
chunk is in it. If anything fails, the old index is left as it was.

Run from the project root, then restart the app:
    python backend/scripts/ingest.py
    python backend/scripts/ingest.py --if-missing
"""

import argparse
import json
import os
from pathlib import Path

import chromadb
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")  # The app reads the same settings

# Config
DATA_DIR = ROOT_DIR / "backend" / "data" / "final"
DB_DIR = ROOT_DIR / "backend" / "data" / "chroma_db"
COLLECTION_NAME = os.getenv("COLLECTION_NAME") or "legali_corpus"
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL") or "BAAI/bge-base-en-v1.5"
BATCH_SIZE = 100


def load_chunks(data_dir):
    chunks = []
    for path in sorted(data_dir.glob("*.json")):
        if path.name.endswith(("_ready.json", "_ready_v2.json")):
            print(f"Loading chunks from: {path.name}")
            with open(path, "r", encoding="utf-8") as f:
                chunks.extend(json.load(f))
    if not chunks:
        raise SystemExit(f"No chunk files found in {data_dir}")
    return chunks


def prepare(chunks):
    """The ids, texts and details to store."""
    ids, texts, details = [], [], []
    seen = {}
    for chunk in chunks:
        # Chroma rejects a whole batch if an ID repeats, so number the repeats
        chunk_id = chunk["id"]
        seen[chunk_id] = seen.get(chunk_id, 0) + 1
        if seen[chunk_id] > 1:
            chunk_id = f"{chunk_id}-dup{seen[chunk_id]}"
        ids.append(chunk_id)
        texts.append(chunk["text"])
        details.append(
            {
                "act": str(chunk.get("act", "")),
                "chapter": str(chunk.get("chapter", "")),
                "section_number": str(chunk.get("number", "")),
                "title": str(chunk.get("title", "")),
                "chunk_index": int(chunk.get("chunk_index", 0)),
            }
        )
    return ids, texts, details


def collection_names(client):
    return [collection.name for collection in client.list_collections()]


def build_index(client, name, model_name, chunks, embed):
    """
    Builds the index called name from the chunks. embed turns a list of texts
    into a list of vectors. Raises an error, leaving any old index in place, if
    not every chunk could be stored.
    """
    ids, texts, details = prepare(chunks)
    vectors = embed(texts)

    building, previous = f"{name}_building", f"{name}_previous"
    # Left over from a run that was interrupted
    if building in collection_names(client):
        client.delete_collection(building)
    collection = client.create_collection(
        name=building,
        metadata={"hnsw:space": "cosine", "embedding_model": model_name},
    )
    try:
        for start in range(0, len(ids), BATCH_SIZE):
            end = start + BATCH_SIZE
            collection.add(
                ids=ids[start:end],
                embeddings=vectors[start:end],
                documents=texts[start:end],
                metadatas=details[start:end],
            )
        if collection.count() != len(ids):
            raise RuntimeError(
                f"Only {collection.count()} of {len(ids)} chunks were stored"
            )
    except BaseException:
        client.delete_collection(building)
        raise

    # Swap the new index in. The old one is kept until the new one has its name.
    if previous in collection_names(client):
        client.delete_collection(previous)
    had_old = name in collection_names(client)
    if had_old:
        client.get_collection(name).modify(name=previous)
    try:
        collection.modify(name=name)
    except BaseException:
        if had_old:
            client.get_collection(previous).modify(name=name)
        raise
    if had_old:
        client.delete_collection(previous)
    return len(ids)


def ingest(if_missing=False):
    print(f"Opening ChromaDB in {DB_DIR}...")
    client = chromadb.PersistentClient(path=str(DB_DIR))
    if if_missing and COLLECTION_NAME in collection_names(client):
        if client.get_collection(COLLECTION_NAME).count():
            print(f"The index '{COLLECTION_NAME}' already exists.")
            return

    chunks = load_chunks(DATA_DIR)
    # A model trained here is given as a folder in the project
    folder = ROOT_DIR / EMBEDDING_MODEL
    if EMBEDDING_MODEL.startswith("training/") and not folder.is_dir():
        raise SystemExit(
            f"The search model folder '{EMBEDDING_MODEL}' does not exist. Train it "
            "(see training/README.md) or remove the model lines from .env."
        )
    embedder = SentenceTransformer(str(folder) if folder.is_dir() else EMBEDDING_MODEL)

    def embed(texts):
        vectors = embedder.encode(
            texts, normalize_embeddings=True, show_progress_bar=True
        )
        return vectors.tolist()

    count = build_index(client, COLLECTION_NAME, EMBEDDING_MODEL, chunks, embed)
    print(f"\nIngestion complete. '{COLLECTION_NAME}' contains {count} chunks.")
    print("Restart the app so that it uses the new index.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--if-missing",
        action="store_true",
        help="do nothing if the index already exists",
    )
    ingest(parser.parse_args().if_missing)
