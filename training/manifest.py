"""
Everything that decides the result of an evaluation run, so that two runs can be
compared: code, data, index, models, prompts and settings.
"""

import hashlib
import json
import platform
import subprocess
import urllib.request
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

from backend.app import choose, rag, retrieval

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = [
    "chromadb", "sentence-transformers", "transformers", "torch", "openai",
    "langchain-community", "rank-bm25",
]  # fmt: skip
CODE = ["backend/app/*.py", "training/*.py"]
DATA = [
    "backend/data/final/legali_corpus.json",
    "backend/data/final/legali_ready.json",
    "training/data/everyday_train.json",
    "training/data/plain_questions.json",
]


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def files_hash(paths):
    """One value for several files: their names and contents."""
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(f"{path.name} {file_hash(path)}\n".encode())
    return digest.hexdigest()


def model_hash(name):
    """A hash of a local model folder. A downloaded model is known by name only."""
    folder = ROOT / name
    if not folder.is_dir():
        return "not a local folder"
    return files_hash(path for path in folder.rglob("*") if path.is_file())


def ollama_digest(model):
    url = rag.LLM_BASE_URL.removesuffix("/v1").rstrip("/") + "/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=5) as reply:
            listed = json.load(reply)["models"]
    except (OSError, ValueError, KeyError):
        return "unknown"
    for item in listed:
        if item["name"] in (model, f"{model}:latest"):
            return item["digest"]
    return "unknown"


def index_hash(collection):
    """The ids and texts stored in the search index."""
    stored = collection.get(include=["documents"])
    digest = hashlib.sha256()
    for chunk_id, text in sorted(zip(stored["ids"], stored["documents"])):
        digest.update(f"{chunk_id}\n{text}\n".encode("utf-8"))
    return digest.hexdigest()


def git(*command):
    done = subprocess.run(
        ["git", *command], cwd=ROOT, capture_output=True, text=True, check=False
    )
    return done.stdout.strip()


def build(system, datasets):
    """datasets maps a name to the file its questions came from."""
    prompts = {
        name: value
        for name, value in vars(choose).items()
        if name.endswith(("PROMPT", "_NOTE"))
    }
    return {
        "made": datetime.now().isoformat(timespec="seconds"),
        "git_commit": git("rev-parse", "HEAD"),
        "uncommitted_changes": bool(git("status", "--porcelain")),
        "code": files_hash(path for pattern in CODE for path in ROOT.glob(pattern)),
        "data": {name: file_hash(ROOT / name) for name in DATA},
        "question_files": {
            name: file_hash(path) for name, path in datasets.items()
        },
        "index": {
            "collection": rag.COLLECTION_NAME,
            "chunks": system.collection.count(),
            "contents": index_hash(system.collection),
        },
        "models": {
            "choose": rag.CHOOSE_MODEL,
            "choose_digest": ollama_digest(rag.CHOOSE_MODEL),
            "embedder": rag.EMBEDDING_NAME,
            "embedder_hash": model_hash(rag.EMBEDDING_NAME),
            "reranker": rag.RERANKER_MODEL,
            "reranker_hash": model_hash(rag.RERANKER_MODEL),
            "examples": choose.EXAMPLE_MODEL,
        },
        "prompts": hashlib.sha256(
            json.dumps(prompts, sort_keys=True).encode()
        ).hexdigest(),
        "settings": {
            "answer_mode": rag.ANSWER_MODE,
            "summary_mode": rag.SUMMARY_MODE,
            "min_relevance": rag.MIN_RELEVANCE,
            "search_device": rag.SEARCH_DEVICE,
            "keyword_weight": retrieval.KEYWORD_WEIGHT,
            "candidates": choose.CANDIDATES,
            "law_places": choose.LAW_PLACES,
            "example_weight": choose.EXAMPLE_WEIGHT,
            "candidate_chars": choose.CANDIDATE_CHARS,
        },
        "python": platform.python_version(),
        "packages": {name: version(name) for name in PACKAGES},
    }
