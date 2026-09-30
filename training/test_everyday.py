"""
Tests a model with plain language questions about held out sections. The right
section is always in the context, among three similar ones.

Run from the project root (after make_questions.py --split val):
    python training/test_everyday.py --name new
    python training/test_everyday.py --name old --adapter training/outputs/v1/adapter
    python training/test_everyday.py --name base --adapter none
"""

import argparse
import json
import random
import re
from pathlib import Path

import torch
from peft import PeftModel
from sentence_transformers import SentenceTransformer
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

from prepare_data import (
    EMBEDDING_MODEL,
    find_similar,
    key_of,
    load_corpus,
    make_context,
    pick_others,
)
from test_questions import BASE_MODEL, REFUSAL_PHRASE, ask

TRAINING_DIR = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--adapter", default=str(TRAINING_DIR / "outputs" / "adapter"))
    parser.add_argument("--samples", type=int, default=60)
    args = parser.parse_args()

    with open(TRAINING_DIR / "data" / "everyday_val.json", "r", encoding="utf-8") as f:
        questions = json.load(f)
    random.Random(0).shuffle(questions)
    questions = questions[: args.samples]

    sections, _ = load_corpus()
    by_key = {key_of(section): section for section in sections}
    targets = [by_key[key_of(item)] for item in questions]
    embedder = SentenceTransformer(EMBEDDING_MODEL, device="cpu")
    similar = find_similar(targets, sections, embedder)

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
        ),
        device_map={"": 0},
    )
    if args.adapter != "none":
        model = PeftModel.from_pretrained(model, args.adapter)
    model.eval()

    results = []
    for i, (item, section) in enumerate(zip(questions, targets), start=1):
        # Seeded by section, so every model sees exactly the same context
        rng = random.Random(key_of(section))
        context = make_context(
            [section], pick_others(section, similar, 3, rng), rng
        )
        # The citation comes early in an answer, so 300 tokens are enough
        answer = ask(model, tokenizer, item["question"], context, max_new_tokens=300)
        cited = re.findall(r"\[Section ([^\]]+)\]", answer)
        results.append(
            dict(
                item,
                answer=answer,
                # The first citation shows which section the answer is based on
                correct=bool(cited) and cited[0] == str(section["number"]),
                named=bool(re.search(rf"Section {section['number']}\b", answer)),
                refused=REFUSAL_PHRASE in answer,
            )
        )
        print(f"{i}/{len(questions)}", flush=True)

    total = len(results)
    scores = {
        "model": args.name,
        "samples": total,
        "cited_correct_section": round(sum(r["correct"] for r in results) / total, 3),
        "named_correct_section": round(sum(r["named"] for r in results) / total, 3),
        "refused": round(sum(r["refused"] for r in results) / total, 3),
    }
    print(json.dumps(scores, indent=2))

    out_file = TRAINING_DIR / "outputs" / f"everyday_{args.name}.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(
            {"scores": scores, "results": results}, f, indent=2, ensure_ascii=False
        )
    print(f"Details saved to {out_file}")


if __name__ == "__main__":
    main()
