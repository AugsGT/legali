"""
Trains the two search models on everyday question and section pairs:

1. the embedding model, which finds sections that match a question
2. the reranker, which chooses between similar sections using the question

Run from the project root (after make_questions.py --split train):
    python training/train_search.py
    python training/train_search.py --plain   (saves to search_*_plain instead)
Then compare with the current search:
    python training/test_search.py
    python training/test_search.py --embedder training/outputs/search_embedder
        --reranker training/outputs/search_reranker
"""

import argparse
import json
import random

import torch
from datasets import Dataset
from sentence_transformers import (
    CrossEncoder,
    CrossEncoderTrainer,
    CrossEncoderTrainingArguments,
    SentenceTransformer,
    SentenceTransformerTrainer,
    SentenceTransformerTrainingArguments,
)
from sentence_transformers.cross_encoder.losses import BinaryCrossEntropyLoss
from sentence_transformers.losses import MultipleNegativesRankingLoss

from prepare_data import (
    EMBEDDING_MODEL,
    OUTPUT_DIR,
    ROOT_DIR,
    hold_out,
    key_of,
    load_corpus,
)

RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"  # the app's reranker
CHUNKS_FILE = ROOT_DIR / "backend" / "data" / "final" / "legali_chunks.json"
MODEL_DIR = ROOT_DIR / "training" / "outputs"
# The app puts this in front of each question
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
HARD_POOL = 10  # wrong sections are taken from the best 10 search results
WRONG_PER_QUESTION = 4


def load_plain_questions():
    """Short everyday questions about common problems (plain_questions.json)."""
    with open(OUTPUT_DIR / "plain_questions.json", "r", encoding="utf-8") as f:
        problems = json.load(f)
    questions = []
    for problem in problems:
        act, number = problem["section"].split()
        for question in problem["train"]:
            questions.append(
                {
                    "act": act,
                    "number": int(number),
                    "question": question,
                    # These also answer the question, so they are never "wrong"
                    "also_ok": [name.replace(" ", "-") for name in problem["also_ok"]],
                }
            )
    return questions


def load_pairs(use_plain):
    """Each training question with its section and some easily confused ones."""
    # The same split as prepare_data.py, so held out sections are never used
    sections, _ = load_corpus()
    train_sections, _ = hold_out(sections, 0.1, random.Random(42))

    # The first chunk of a section holds its title and main rule
    first_chunk = {}
    with open(CHUNKS_FILE, "r", encoding="utf-8") as f:
        for chunk in json.load(f):
            first_chunk.setdefault(f"{chunk['act']}-{chunk['number']}", chunk["text"])

    with open(OUTPUT_DIR / "everyday_train.json", "r", encoding="utf-8") as f:
        questions = json.load(f)
    if use_plain:
        # These cover common sections, including some held out from the others
        questions += load_plain_questions()

    keys = [key_of(section) for section in train_sections]
    passages = [first_chunk[key] for key in keys]

    # The wrong sections are the ones the current search confuses with the right one
    searcher = SentenceTransformer(EMBEDDING_MODEL)
    passage_vectors = searcher.encode(
        passages, normalize_embeddings=True, batch_size=16
    )
    question_vectors = searcher.encode(
        [QUERY_PREFIX + q["question"] for q in questions],
        normalize_embeddings=True,
        batch_size=16,
    )
    scores = question_vectors @ passage_vectors.T

    rng = random.Random(0)
    pairs = []
    for item, row in zip(questions, scores):
        right = key_of(item)
        allowed = [right] + item.get("also_ok", [])
        ranked = [i for i in row.argsort()[::-1] if keys[i] not in allowed][:HARD_POOL]
        wrong = [passages[i] for i in rng.sample(ranked, WRONG_PER_QUESTION)]
        pairs.append((item["question"], first_chunk[right], wrong))
    return pairs


def train_embedder(pairs, output):
    rows = [
        {"anchor": QUERY_PREFIX + question, "positive": right, "negative": other}
        for question, right, wrong in pairs
        for other in wrong[:2]
    ]
    model = SentenceTransformer(EMBEDDING_MODEL)
    model.max_seq_length = 384
    trainer = SentenceTransformerTrainer(
        model=model,
        args=SentenceTransformerTrainingArguments(
            output_dir=str(output),
            num_train_epochs=2,
            per_device_train_batch_size=16,
            learning_rate=1e-5,
            warmup_steps=20,
            bf16=True,
            batch_sampler="no_duplicates",
            save_strategy="no",
            logging_steps=20,
            report_to="none",
        ),
        train_dataset=Dataset.from_list(rows).shuffle(seed=0),
        loss=MultipleNegativesRankingLoss(model),
    )
    trainer.train()
    model.save(str(output))
    print(f"Embedding model saved to {output}")


def train_reranker(pairs, output):
    rows = []
    for question, right, wrong in pairs:
        rows.append({"query": question, "passage": right, "label": 1.0})
        rows += [
            {"query": question, "passage": other, "label": 0.0} for other in wrong
        ]
    model = CrossEncoder(RERANKER_MODEL)
    trainer = CrossEncoderTrainer(
        model=model,
        args=CrossEncoderTrainingArguments(
            output_dir=str(output),
            num_train_epochs=2,
            per_device_train_batch_size=16,
            learning_rate=2e-5,
            warmup_steps=50,
            bf16=True,
            save_strategy="no",
            logging_steps=50,
            report_to="none",
        ),
        train_dataset=Dataset.from_list(rows).shuffle(seed=0),
        # There are more wrong rows than right ones, so right ones count more
        loss=BinaryCrossEntropyLoss(
            model, pos_weight=torch.tensor(float(WRONG_PER_QUESTION))
        ),
    )
    trainer.train()
    model.save_pretrained(str(output))
    print(f"Reranker saved to {output}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--plain", action="store_true", help="also train on plain_questions.json"
    )
    args = parser.parse_args()
    ending = "_plain" if args.plain else ""

    pairs = load_pairs(args.plain)
    print(f"{len(pairs)} questions with their sections")
    train_embedder(pairs, MODEL_DIR / f"search_embedder{ending}")
    torch.cuda.empty_cache()
    train_reranker(pairs, MODEL_DIR / f"search_reranker{ending}")


if __name__ == "__main__":
    main()
