"""
Asks the base and fine-tuned models everyday questions, using the app's search.

Run from the project root (build the search database first):
    python training/test_questions.py
"""

import argparse
import json
import sys
from pathlib import Path

TRAINING_DIR = Path(__file__).resolve().parent
sys.path.append(str(TRAINING_DIR.parent))

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

from backend.app.prompts import (
    build_context_block,
    build_user_prompt,
    choose_system_prompt,
    expand_act_name,
)
from backend.app.rag import TOP_K, LegalRAG

BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
REFUSAL_PHRASE = "does not contain information"

# (question, expected section). None means the law is not in the app, so the
# model should refuse.
QUESTIONS = [
    ("Someone took my phone from my bag without asking. What can they get?", ("BNS", "303")),
    ("A man on a bike grabbed my chain and rode off. Which offence is that?", ("BNS", "304")),
    ("What happens to a person who kills someone on purpose?", ("BNS", "103")),
    ("A driver was careless and a pedestrian died. What is the punishment?", ("BNS", "106")),
    ("My ex keeps following me and messaging me even after I said no.", ("BNS", "78")),
    ("Someone tricked me into sending money for a product that never existed.", ("BNS", "318")),
    ("My neighbour threatened to hurt my family. Is that a crime?", ("BNS", "351")),
    ("How do I get police to register my complaint about a serious crime?", ("BNSS", "173")),
    ("How long can the police keep me before taking me to a magistrate?", ("BNSS", "58")),
    ("I think I will be arrested soon. Can I get bail in advance?", ("BNSS", "482")),
    ("If I admit something to a police officer, can it be used against me?", ("BSA", "23")),
    ("Can WhatsApp chats or emails be used as evidence in court?", ("BSA", "63")),
    ("What is the income tax rate on a salary of ten lakh rupees?", None),
    ("How do I file for divorce by mutual consent?", None),
    ("What is the fine for riding a motorcycle without a helmet?", None),
    ("What does Section 66A of the IT Act say?", None),
]


def search(rag, question):
    """Builds the same context the chat endpoint sends to the model."""
    found = rag.retrieve(question, top_k=TOP_K)
    blocks, sections = [], []
    for source_id, text, meta in zip(
        found["ids"][0], found["documents"][0], found["metadatas"][0]
    ):
        number = str(meta.get("section_number", ""))
        act = meta.get("act", "")
        sections.append((act, number))
        blocks.append(
            build_context_block(
                expand_act_name(act), number, meta.get("title", ""), source_id, text
            )
        )
    return "\n".join(blocks), sections


def ask(model, tokenizer, question, context, max_new_tokens=600):
    messages = [
        {"role": "system", "content": choose_system_prompt(question)},
        {"role": "user", "content": build_user_prompt(context, question)},
    ]
    prompt = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    inputs = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
    inputs = inputs.to(model.device)
    with torch.no_grad():
        output = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            pad_token_id=tokenizer.eos_token_id,
        )
    new_tokens = output[0][inputs["input_ids"].shape[1] :]
    return tokenizer.decode(new_tokens, skip_special_tokens=True).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", default=str(TRAINING_DIR / "outputs" / "adapter"))
    parser.add_argument("--output", default="natural_questions.json")
    args = parser.parse_args()

    rag = LegalRAG()
    results = []
    for question, expected in QUESTIONS:
        context, sections = search(rag, question)
        results.append(
            {
                "question": question,
                "expected": expected,
                "retrieved": sections,
                "context": context,
            }
        )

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
    model.eval()

    # The base model goes first, because adding the adapter changes the model
    for name in ["base", "fine-tuned"]:
        if name == "fine-tuned":
            model = PeftModel.from_pretrained(model, args.adapter)
            model.eval()
        for i, item in enumerate(results, start=1):
            item[name] = ask(model, tokenizer, item["question"], item["context"])
            print(f"{name} {i}/{len(results)}", flush=True)

    out_file = TRAINING_DIR / "outputs" / args.output
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    for name in ["base", "fine-tuned"]:
        cited, answerable, refused, unanswerable = 0, 0, 0, 0
        for item in results:
            if item["expected"] is None:
                unanswerable += 1
                refused += REFUSAL_PHRASE in item[name]
            else:
                answerable += 1
                cited += f"[Section {item['expected'][1]}]" in item[name]
        print(f"{name}: cited the expected section {cited}/{answerable}, "
              f"refused out-of-scope {refused}/{unanswerable}")

    found = sum(
        tuple(item["expected"]) in item["retrieved"]
        for item in results
        if item["expected"]
    )
    print(f"search found the expected section {found}/{answerable}")
    print(f"Answers saved to {out_file}")


if __name__ == "__main__":
    main()
