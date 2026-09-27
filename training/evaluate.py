"""
Measures the model on sections it never saw in training.

Run from the project root:
    python training/evaluate.py --base-only    (before fine-tuning)
    python training/evaluate.py                (after fine-tuning)
"""

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

TRAINING_DIR = Path(__file__).resolve().parent
BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
REFUSAL_PHRASE = "does not contain information"


def word_overlap(prediction, reference):
    """F1 score on shared words (1.0 means the same words)."""
    pred = re.findall(r"\w+", prediction.lower())
    ref = re.findall(r"\w+", reference.lower())
    common = sum((Counter(pred) & Counter(ref)).values())
    if common == 0:
        return 0.0
    precision = common / len(pred)
    recall = common / len(ref)
    return 2 * precision * recall / (precision + recall)


def average(values):
    return sum(values) / len(values) if values else 0.0


def print_comparison(base_file, scores, results):
    """Shows the base model and the fine-tuned model side by side."""
    if not base_file.exists():
        print("No base model scores found. Run with --base-only to compare.")
        return

    with open(base_file, "r", encoding="utf-8") as f:
        base = json.load(f)

    # Scores are only comparable if both models answered the same questions
    old_questions = [(r["section"], r["reference"]) for r in base["results"]]
    new_questions = [(r["section"], r["reference"]) for r in results]
    if old_questions != new_questions:
        print(
            "The base model was scored on different examples. "
            "Run it again with --base-only and the same --samples."
        )
        return

    print(f"\n{'Metric':<20}{'Base':>10}{'Fine-tuned':>14}{'Change':>10}")
    for name in [
        "correct_citation",
        "word_overlap_f1",
        "correct_refusal",
        "wrong_refusal",
    ]:
        before = base["scores"][name]
        after = scores[name]
        print(f"{name:<20}{before:>10.3f}{after:>14.3f}{after - before:>+10.3f}")
    print("Higher is better, except for wrong_refusal.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=BASE_MODEL)
    parser.add_argument("--adapter", default=str(TRAINING_DIR / "outputs" / "adapter"))
    parser.add_argument("--base-only", action="store_true")
    parser.add_argument("--samples", type=int, default=60)
    parser.add_argument("--max-new-tokens", type=int, default=600)
    args = parser.parse_args()

    with open(TRAINING_DIR / "data" / "val.jsonl", "r", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    random.Random(0).shuffle(rows)
    rows = rows[: args.samples]

    tokenizer = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForCausalLM.from_pretrained(
        args.model,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
        ),
        device_map={"": 0},
    )
    if not args.base_only:
        model = PeftModel.from_pretrained(model, args.adapter)
    model.eval()

    citation_hits, overlaps, refusals, false_refusals = [], [], [], []
    results = []

    for i, row in enumerate(rows, start=1):
        messages = row["messages"]
        prompt = tokenizer.apply_chat_template(
            messages[:-1], tokenize=False, add_generation_prompt=True
        )
        inputs = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
        inputs = inputs.to(model.device)
        with torch.no_grad():
            output = model.generate(
                **inputs,
                max_new_tokens=args.max_new_tokens,
                do_sample=False,
                pad_token_id=tokenizer.eos_token_id,
            )
        new_tokens = output[0][inputs["input_ids"].shape[1] :]
        prediction = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
        reference = messages[-1]["content"]
        refused = REFUSAL_PHRASE in prediction

        if row["task"] == "refusal":
            refusals.append(refused)
        else:
            number = row["section"].split("-")[1]
            citation_hits.append(f"[Section {number}]" in prediction)
            overlaps.append(word_overlap(prediction, reference))
            false_refusals.append(refused)

        results.append(
            {
                "task": row["task"],
                "section": row["section"],
                "prediction": prediction,
                "reference": reference,
            }
        )
        print(f"{i}/{len(rows)}", end="\r")

    scores = {
        "model": "base" if args.base_only else "fine-tuned",
        "samples": len(rows),
        "correct_citation": round(average(citation_hits), 3),
        "word_overlap_f1": round(average(overlaps), 3),
        "correct_refusal": round(average(refusals), 3),
        "wrong_refusal": round(average(false_refusals), 3),
    }
    print(json.dumps(scores, indent=2))

    out_dir = TRAINING_DIR / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"eval_{scores['model']}.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump({"scores": scores, "results": results}, f, indent=2, ensure_ascii=False)
    print(f"Details saved to {out_file}")

    if not args.base_only:
        print_comparison(out_dir / "eval_base.json", scores, results)


if __name__ == "__main__":
    main()
