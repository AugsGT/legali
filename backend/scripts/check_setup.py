"""
Says what is missing before the app can run. It loads no models.

Run from the project root:
    python backend/scripts/check_setup.py
"""

import hashlib
import json
import os
import sys
from pathlib import Path

import chromadb
import httpx
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")  # The app reads the same settings

DATA_DIR = ROOT_DIR / "backend" / "data"
EXAMPLE_FILES = ["everyday_train.json", "plain_questions.json"]
DATA_FILES = ["legali_corpus.json", "legali_chunks.json", "legali_ready.json"]


class Report:
    def __init__(self):
        self.problems = 0

    def line(self, good, text, fix=""):
        print(f"{'OK     ' if good else 'MISSING'} {text}")
        if not good:
            self.problems += 1
            if fix:
                print(f"        {fix}")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_data(report):
    for name in DATA_FILES:
        path = DATA_DIR / "final" / name
        report.line(path.is_file(), f"law data {name}", "See backend/data/README.md")

    # The PDFs are only needed to rebuild the law data
    with open(DATA_DIR / "official.sha256", "r", encoding="utf-8") as f:
        for expected, name in (line.split() for line in f if line.strip()):
            path = DATA_DIR / "official" / name
            if not path.is_file():
                print(f"note    {name} not downloaded (only needed to rebuild)")
            else:
                report.line(
                    sha256(path) == expected,
                    f"official {name} is the tested file",
                    "It differs from the file the law data was built from.",
                )


def check_examples(report):
    for name in EXAMPLE_FILES:
        path = ROOT_DIR / "training" / "data" / name
        report.line(path.is_file(), f"example questions {name}")


def check_search(report):
    model = os.getenv("EMBEDDING_MODEL") or "BAAI/bge-base-en-v1.5"
    reranker = os.getenv("RERANKER_MODEL") or ""
    for name in [model, reranker]:
        if name.startswith("training/"):
            report.line(
                (ROOT_DIR / name).is_dir(),
                f"trained search model {name}",
                "Run: python training/train_search.py --plain (needs a graphics "
                "card), or remove the model lines from .env",
            )

    collection = os.getenv("COLLECTION_NAME") or "legali_corpus"
    client = chromadb.PersistentClient(path=str(DATA_DIR / "chroma_db"))
    fix = "Run: python backend/scripts/ingest.py"
    if collection not in [c.name for c in client.list_collections()]:
        report.line(False, f"search index {collection}", fix)
        return
    index = client.get_collection(collection)
    with open(DATA_DIR / "final" / "legali_ready.json", "r", encoding="utf-8") as f:
        expected = len(json.load(f))
    # Added PDFs make the index larger than the three laws
    report.line(
        index.count() >= expected,
        f"search index {collection} ({index.count()} chunks, at least {expected})",
        fix,
    )
    built_with = (index.metadata or {}).get("embedding_model")
    if built_with:
        report.line(
            built_with == model, f"index built with the selected model {model}", fix
        )
    if os.getenv("MIN_RELEVANCE") and not reranker.startswith("training/"):
        report.line(
            False,
            "MIN_RELEVANCE fits the reranker",
            "It was chosen for the trained reranker. Remove it from .env.",
        )


def check_language_model(report):
    url = os.getenv("LLM_BASE_URL")
    if not url:
        key = os.getenv("OPENROUTER_API_KEY", "")
        report.line(
            bool(key) and "your_api_key" not in key,
            "OpenRouter API key",
            "Add it to .env, or choose a local Ollama model there",
        )
        return
    mode = os.getenv("ANSWER_MODE", "direct").lower()
    default = os.getenv("LLM_MODEL") or ""
    wanted = {
        "choose": os.getenv("CHOOSE_MODEL") or "qwen2.5:7b-instruct",
        "staged": os.getenv("STAGED_MODEL") or default,
    }.get(mode, default)
    try:
        listed = httpx.get(f"{url.rstrip('/')}/models", timeout=5).json()["data"]
    except (httpx.HTTPError, ValueError, KeyError):
        report.line(False, f"language model server at {url}", "Start Ollama")
        return
    names = {item["id"] for item in listed}
    names |= {name.removesuffix(":latest") for name in names}
    report.line(
        wanted in names, f"language model {wanted}", f"Run: ollama pull {wanted}"
    )


def main():
    report = Report()
    if not (ROOT_DIR / ".env").is_file():
        report.line(False, ".env settings file", "Copy .env.example to .env")
    check_data(report)
    check_examples(report)
    check_search(report)
    check_language_model(report)
    if report.problems:
        sys.exit(f"\n{report.problems} thing(s) to fix before the app can run.")
    print("\nEverything needed is in place.")


if __name__ == "__main__":
    main()
