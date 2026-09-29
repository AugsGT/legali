"""
Asks a local Ollama model to write an everyday question for each section,
without naming the section. Needs Ollama running.

Run from the project root:
    python training/make_questions.py --split val      (for testing)
    python training/make_questions.py --split train    (for training)

Progress is saved as it goes, so a stopped run continues where it left off.
"""

import argparse
import json
import random
import re
from pathlib import Path

from openai import OpenAI

from prepare_data import hold_out, load_corpus

TRAINING_DIR = Path(__file__).resolve().parent
DATA_DIR = TRAINING_DIR / "data"
OLLAMA_URL = "http://localhost:11434/v1"
ATTEMPTS = 3

# Words an ordinary person would not use, or that give the answer away
BANNED_WORDS = (
    r"\b(section|sub-section|sanhita|adhiniyam|bns|bnss|bsa|"
    r"this rule|this law|this provision)\b|\d{3}"
)

PROMPT = """Below is a rule from Indian law.

TITLE: {title}
TEXT: {text}

Write ONE question that an ordinary person in India might type into a legal help
chat when this rule is the answer to their problem.
{style}
Use simple everyday English, under 35 words. The question must be about exactly
what this rule covers. Do not mention section numbers, the name of any law, or
the words of the title. Reply with the question only."""

# Used in turn, so that the questions do not all sound the same
STYLES = [
    "Begin with what happened to them, then ask.",
    "Make it a short direct question, without any story.",
    "Make it about something that happened to a relative, friend or neighbour.",
    "Begin with a word such as Can, What, How, Who or When.",
]


def is_good(question, title):
    lower = question.lower()
    if not question.endswith("?") or len(question) > 300:
        return False
    if re.search(BANNED_WORDS, lower):
        return False
    return title.rstrip(".").lower() not in lower


def write_question(client, model, section, style):
    prompt = PROMPT.format(
        title=section["title"], text=section["text"][:1500], style=style
    )
    for attempt in range(ATTEMPTS):
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.4,
            max_tokens=100,
            seed=attempt,
        )
        question = response.choices[0].message.content.strip().strip('"')
        if is_good(question, section["title"]):
            return question
    return None


def save(path, questions):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(questions, f, indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen2.5:7b-instruct")
    parser.add_argument("--split", choices=["train", "val"], default="val")
    args = parser.parse_args()

    # The same split as prepare_data.py, so val sections are never trained on
    sections, _ = load_corpus()
    train, val = hold_out(sections, 0.1, random.Random(42))
    group = train if args.split == "train" else val
    group = [s for s in group if not s["title"].lower().startswith("definitions")]

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    output_file = DATA_DIR / f"everyday_{args.split}.json"
    questions = []
    if output_file.exists():
        with open(output_file, "r", encoding="utf-8") as f:
            questions = json.load(f)
    done = {(q["act"], q["number"]) for q in questions}

    client = OpenAI(base_url=OLLAMA_URL, api_key="local")
    for i, section in enumerate(group, start=1):
        if (section["act"], section["number"]) in done:
            continue
        style = STYLES[i % len(STYLES)]
        question = write_question(client, args.model, section, style)
        if question:
            questions.append(
                {
                    "act": section["act"],
                    "number": section["number"],
                    "title": section["title"],
                    "question": question,
                }
            )
            save(output_file, questions)
        print(f"{i}/{len(group)}", flush=True)

    save(output_file, questions)
    print(f"{len(questions)} questions for {len(group)} sections -> {output_file}")


if __name__ == "__main__":
    main()
