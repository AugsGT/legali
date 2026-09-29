"""
Builds the fine-tuning dataset from the statute text.

Every answer is copied from the section text, so the model learns to answer
from the given context and to cite sections. It does not use another LLM.

Run from the project root:
    python training/prepare_data.py
"""

import argparse
import json
import random
import re
import sys
from pathlib import Path

from sentence_transformers import SentenceTransformer

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT_DIR))

from backend.app.prompts import (
    COMPARE_PROMPT,
    SYSTEM_PROMPT,
    build_context_block,
    build_user_prompt,
    expand_act_name,
)
from backend.app.parse_schedule import row_to_text

CORPUS_FILE = ROOT_DIR / "backend" / "data" / "final" / "legali_corpus.json"
OUTPUT_DIR = ROOT_DIR / "training" / "data"

# Character limits keep each example inside the training token limit
MAX_TARGET_CHARS = 2200
MAX_DISTRACTOR_CHARS = 450

# The other sections in a context are chosen from the most similar ones, because
# the app's search returns look-alike sections
EMBEDDING_MODEL = "BAAI/bge-base-en-v1.5"  # the model the app searches with
SIMILAR_COUNT = 8

REFUSAL = (
    "The provided legal material does not contain information to answer this query."
)


def clean_text(text):
    return re.sub(r"\s+", " ", text).strip()


def load_corpus():
    """Returns the Act sections and the First Schedule entries separately."""
    with open(CORPUS_FILE, "r", encoding="utf-8") as f:
        corpus = json.load(f)

    sections, schedule = [], []
    for item in corpus:
        item = dict(item, title=clean_text(item["title"]))
        if "rows" in item:
            schedule.append(item)
        else:
            item["text"] = clean_text(item["text"])
            sections.append(item)
    return sections, schedule


def shorten(text, limit):
    """Cuts text at the last full sentence before the limit."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = cut.rfind(". ")
    if end > limit // 3:
        return cut[: end + 1]
    return cut.rsplit(" ", 1)[0]


def split_points(text):
    """Splits a section at sub-sections, explanations and illustrations."""
    pattern = (
        r"(?<=[.:;—–]) (?=\(\d{1,2}\) |\([a-z]\) |Explanation|Illustration"
        r"|Provided |Exception)"
    )
    parts = [p.strip() for p in re.split(pattern, text)]
    return [p for p in parts if len(p) > 15]


def cite(sentence, number):
    sentence = sentence.rstrip(" .;:,—–")
    return f"{sentence} [Section {number}]."


def answer_from_text(section, text):
    act = expand_act_name(section["act"])
    number = section["number"]
    parts = split_points(text)[:8]

    lines = [f"Under Section {number} of the {act} ({section['title'].rstrip('.')}):"]
    lines.append("")
    for part in parts:
        lines.append("- " + cite(part, number))
    return "\n".join(lines)


def punishment_sentences(text):
    sentences = re.split(r"(?<=\.) (?=[A-Z(])", text)
    found = []
    for sentence in sentences:
        lower = sentence.lower()
        if "shall be punish" in lower or "shall be liable" in lower:
            # Illustrations describe examples, not the punishment itself
            if not sentence.startswith("Illustration"):
                found.append(sentence)
    return found[:4]


def make_context(target, others, rng):
    """Puts the target section among a few unrelated ones, like retrieval does."""
    blocks = []
    for section, limit in [(t, MAX_TARGET_CHARS) for t in target] + [
        (o, MAX_DISTRACTOR_CHARS) for o in others
    ]:
        blocks.append(
            build_context_block(
                expand_act_name(section["act"]),
                section["number"],
                section["title"],
                f"{section['act']}-{section['number']}-1",
                # The app's search results start with the title, so do the same
                f"{section['title']}\n{shorten(section['text'], limit)}",
            )
        )
    rng.shuffle(blocks)
    return "\n".join(blocks)


def make_example(task, section, system, context, question, answer):
    return {
        "task": task,
        "section": f"{section['act']}-{section['number']}",
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": build_user_prompt(context, question)},
            {"role": "assistant", "content": answer},
        ],
    }


def key_of(entry):
    return f"{entry['act']}-{entry['number']}"


def find_similar(targets, pool, embedder):
    """For each target, lists the sections in the pool that are most like it."""

    def embed(items):
        texts = [f"{item['title']}\n{item['text'][:1500]}" for item in items]
        return embedder.encode(texts, normalize_embeddings=True, batch_size=16)

    scores = embed(targets) @ embed(pool).T
    similar = {}
    for target, row in zip(targets, scores):
        ranked = [pool[i] for i in row.argsort()[::-1]]
        ranked = [item for item in ranked if key_of(item) != key_of(target)]
        similar[key_of(target)] = ranked[:SIMILAR_COUNT]
    return similar


def pick_others(section, similar, count, rng):
    return rng.sample(similar[key_of(section)], count)


def examples_for_section(section, similar, rng):
    examples = []
    act = section["act"]
    number = section["number"]
    title = section["title"].rstrip(".")
    text = shorten(section["text"], MAX_TARGET_CHARS)

    # 1. Ask by section number
    question = rng.choice(
        [
            f"What does Section {number} of the {act} say?",
            f"Explain Section {number} of the {expand_act_name(act)}.",
            f"What is section {number} {act}?",
        ]
    )
    context = make_context([section], pick_others(section, similar, 3, rng), rng)
    answer = answer_from_text(section, text)
    examples.append(
        make_example("section", section, SYSTEM_PROMPT, context, question, answer)
    )

    # 2. Ask by topic
    question = rng.choice(
        [
            f"What is the law on '{title}' under the {act}?",
            f"Which provision deals with {title.lower()}, and what does it say?",
            f"{title} - what are the rules?",
        ]
    )
    context = make_context([section], pick_others(section, similar, 3, rng), rng)
    examples.append(
        make_example("topic", section, SYSTEM_PROMPT, context, question, answer)
    )

    # 3. Ask about the punishment
    sentences = punishment_sentences(text)
    if act == "BNS" and sentences:
        topic = re.sub(r"^(Punishment for|Punishment of)\s+", "", title)
        question = rng.choice(
            [
                f"What is the punishment for {topic.lower()}?",
                f"What is the penalty under the {act} for {topic.lower()}?",
            ]
        )
        lines = [f"Under Section {number} of the {expand_act_name(act)}:", ""]
        lines += ["- " + cite(s, number) for s in sentences]
        context = make_context(
            [section], pick_others(section, similar, 3, rng), rng
        )
        examples.append(
            make_example(
                "punishment",
                section,
                SYSTEM_PROMPT,
                context,
                question,
                "\n".join(lines),
            )
        )

    # 4. Refusal: the section being asked about is not in the context
    if rng.random() < 0.35:
        others = pick_others(section, similar, 4, rng)
        context = make_context([], others, rng)
        question = rng.choice(
            [
                f"What does Section {number} of the {act} say?",
                f"What is the law on '{title}'?",
            ]
        )
        examples.append(
            make_example(
                "refusal", section, SYSTEM_PROMPT, context, question, REFUSAL
            )
        )

    # 5. Compare two sections
    if rng.random() < 0.2:
        picked = pick_others(section, similar, 3, rng)
        other = picked[0]
        pair = [section, other]
        context = make_context(pair, picked[1:], rng)
        question = (
            f"What is the difference between Section {number} of the {act} "
            f"and Section {other['number']} of the {other['act']}?"
        )
        lines = []
        for item in pair:
            first = split_points(shorten(item["text"], MAX_TARGET_CHARS))[:2]
            lines.append(f"**Section {item['number']} ({item['title'].rstrip('.')})**")
            lines += ["- " + cite(shorten(p, 500), item["number"]) for p in first]
            lines.append("")
        lines.append(
            f"The key difference is that Section {number} deals with "
            f"{title.lower()} [Section {number}], while Section {other['number']} "
            f"deals with {other['title'].rstrip('.').lower()} "
            f"[Section {other['number']}]."
        )
        examples.append(
            make_example(
                "compare",
                section,
                COMPARE_PROMPT,
                context,
                question,
                "\n".join(lines),
            )
        )

    return examples


def definition_examples(section, similar, rng):
    """One question for each defined word in a 'Definitions' section."""
    pattern = r"\((?:\d{1,2}|[a-z]{1,2})\) [“\"]([^”\"]{2,60})[”\"]"
    matches = list(re.finditer(pattern, section["text"]))

    examples = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(section["text"])
        term = match.group(1).strip()
        definition = shorten(section["text"][match.start() : end].strip(), 900)

        # The context holds only this part of the long definitions section
        part = dict(section, text=definition)
        context = make_context([part], pick_others(section, similar, 3, rng), rng)
        question = rng.choice(
            [
                f"What does '{term}' mean under the {section['act']}?",
                f"Define '{term}' under the {expand_act_name(section['act'])}.",
            ]
        )
        body = re.sub(r"^\([a-z0-9]+\) ", "", definition)
        answer = (
            f"Under Section {section['number']} of the "
            f"{expand_act_name(section['act'])}, " + cite(body, section["number"])
        )
        examples.append(
            make_example("definition", section, SYSTEM_PROMPT, context, question, answer)
        )
    return examples


def schedule_examples(entry, similar, rng):
    """Is the offence bailable and cognizable, and which court tries it?"""
    number = entry["number"]
    bns_number = entry["rows"][0]["number"]
    row = entry["rows"][0]
    offence = row["offence"].rstrip(".")

    context = make_context([entry], pick_others(entry, similar, 3, rng), rng)
    question = rng.choice(
        [
            f"Is the offence under section {bns_number} of the BNS bailable?",
            f"Is the offence under BNS {bns_number} cognizable, and who tries it?",
            f"Is '{offence.lower()}' a bailable offence?",
        ]
    )

    lines = []
    text = shorten(entry["text"], MAX_TARGET_CHARS)
    for row in entry["rows"]:
        if row_to_text(row) not in text:
            break  # this row was cut from the context
        lines.append(
            "- "
            + cite(
                f"Section {row['section']} of the BNS ({row['offence'].rstrip('.')}): "
                f"cognizable status: {row['cognizable'].rstrip('.')}; "
                f"bail status: {row['bailable'].rstrip('.')}; "
                f"triable by: {row['court'].rstrip('.')}; "
                f"punishment: {row['punishment'].rstrip('.')}",
                number,
            )
        )
    if not lines:
        return []

    answer = "Under the First Schedule of the BNSS:\n\n" + "\n".join(lines)
    return [
        make_example("schedule", entry, SYSTEM_PROMPT, context, question, answer)
    ]


def everyday_examples(name, group, similar, rng):
    """Plain language questions written by make_questions.py, if there are any."""
    path = OUTPUT_DIR / f"everyday_{name}.json"
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        questions = json.load(f)
    by_key = {key_of(section): section for section in group}

    examples = []
    for item in questions:
        section = by_key[key_of(item)]
        text = shorten(section["text"], MAX_TARGET_CHARS)

        context = make_context([section], pick_others(section, similar, 3, rng), rng)
        answer = answer_from_text(section, text)
        examples.append(
            make_example(
                "everyday", section, SYSTEM_PROMPT, context, item["question"], answer
            )
        )

        # The same kind of question when the right section was not found
        if rng.random() < 0.25:
            context = make_context([], pick_others(section, similar, 4, rng), rng)
            examples.append(
                make_example(
                    "refusal",
                    section,
                    SYSTEM_PROMPT,
                    context,
                    item["question"],
                    REFUSAL,
                )
            )
    return examples


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def hold_out(items, fraction, rng):
    shuffled = items[:]
    rng.shuffle(shuffled)
    count = int(len(shuffled) * fraction)
    return shuffled[count:], shuffled[:count]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--val-fraction", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    sections, schedule = load_corpus()

    # Whole entries are held out, so validation uses text never seen in training
    train_sections, val_sections = hold_out(sections, args.val_fraction, rng)
    train_schedule, val_schedule = hold_out(schedule, args.val_fraction, rng)

    embedder = SentenceTransformer(EMBEDDING_MODEL)
    splits = {}
    # Training must not see held out text, so it only picks from training
    # sections. Validation can pick from every section, as the app does.
    for name, group, entries, pool in [
        ("train", train_sections, train_schedule, train_sections),
        ("val", val_sections, val_schedule, sections),
    ]:
        similar = find_similar(group + entries, pool, embedder)
        rows = []
        for section in group:
            if section["title"].lower().startswith("definitions"):
                rows += definition_examples(section, similar, rng)
            else:
                rows += examples_for_section(section, similar, rng)
        for entry in entries:
            rows += schedule_examples(entry, similar, rng)
        rows += everyday_examples(name, group, similar, rng)
        rng.shuffle(rows)
        splits[name] = rows

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, rows in splits.items():
        path = OUTPUT_DIR / f"{name}.jsonl"
        write_jsonl(path, rows)
        counts = {}
        for row in rows:
            counts[row["task"]] = counts.get(row["task"], 0) + 1
        print(f"{path.name}: {len(rows)} examples {counts}")


if __name__ == "__main__":
    main()
