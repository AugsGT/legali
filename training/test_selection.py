"""
Compares ways of choosing a section, with the search results held fixed.
Stage 2 changed the app from "previous" to "longer".

Uses the dev questions only (plain_questions.json "test" questions, and
oos_dev_questions.json for questions that should be refused). The sets in
evaluate_app.py are kept for measuring the chosen change afterwards.

None of these questions has been reviewed by a lawyer.

Run from the project root (Ollama must be running):
    python training/test_selection.py --variants previous longer
    python training/test_selection.py --variants previous longer --unseen
"""

import argparse
import asyncio
import contextlib
import io
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("SEARCH_DEVICE", "cpu")

TRAINING_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = TRAINING_DIR / "outputs" / "selection"
sys.path.append(str(TRAINING_DIR.parent))

from openai import AsyncOpenAI

from backend.app import choose
from backend.app.rag import CHOOSE_MODEL, MIN_RELEVANCE, LegalRAG
from backend.app.staged import shorten
from evaluate_search import dev_questions
from make_questions import OLLAMA_URL

LAW_NAMES = {"BNS": "offences law", "BNSS": "procedure law", "BSA": "evidence law"}


def describe_current(key, section):
    return f"{section['title']}\n{shorten(section['text'], 500)}"


def describe_names(key, section):
    return (
        f"{key[0]} section {key[1]} ({LAW_NAMES[key[0]]}): "
        f"{describe_current(key, section)}"
    )


def describe_longer(key, section):
    return f"{section['title']}\n{shorten(section['text'], 900)}"


def describe_ends(key, section):
    """The start of the section and its end, where the punishment often is."""
    text = section["text"]
    if len(text) <= 500:
        return f"{section['title']}\n{text}"
    end = text[-200:].split(" ", 1)[1]
    return f"{section['title']}\n{shorten(text, 320)} ... {end}"


def describe_names_longer(key, section):
    return f"{key[0]} section {key[1]} ({LAW_NAMES[key[0]]}): " + describe_longer(
        key, section
    )


# Extra rules that were tried in Stage 2 and not kept: they helped on the dev
# questions but chose special offences for plain punishment questions
PREVIOUS_PROMPT = choose.CHOOSE_PROMPT
CLEARER_PROMPT = PREVIOUS_PROMPT.replace(
    "- Prefer the most exact section over a general one.\n",
    "- Prefer the most exact section over a general one. Do not pick a special or\n"
    "  more serious form of something unless the question mentions what makes it\n"
    "  special.\n"
    "- If they ask what offence something is, or its punishment, pick the section\n"
    "  that says what the offence is or how it is punished, not one about which\n"
    "  court hears it.\n",
)
assert CLEARER_PROMPT != PREVIOUS_PROMPT

SECOND_PROMPT = """A person in India asked a legal help service:

"{question}"

These sections of law may answer it. Read each one to the end.

{candidates}

Which ONE answers this person best? Compare what each section requires with what
the question says. Do not pick a special or more serious form of something unless
the question mentions what makes it special.

Reply in JSON, in this order:
{{"difference": "how these sections differ, in one or two sentences",
 "best": number of the best section}}"""

# name: (how a candidate is shown, prompt, second look)
VARIANTS = {
    "previous": (describe_current, PREVIOUS_PROMPT, None),
    "names": (describe_names, PREVIOUS_PROMPT, None),
    "longer": (describe_longer, PREVIOUS_PROMPT, None),
    "ends": (describe_ends, PREVIOUS_PROMPT, None),
    "prompt": (describe_current, CLEARER_PROMPT, None),
    # A second look at full text: only the sections the model listed
    "second": (describe_current, PREVIOUS_PROMPT, 0),
    # The same, with the two best search results added
    "second+2": (describe_current, PREVIOUS_PROMPT, 2),
    # The changes that helped, combined
    "longer+prompt": (describe_longer, CLEARER_PROMPT, None),
    "names+prompt": (describe_names, CLEARER_PROMPT, None),
    "names+longer": (describe_names_longer, PREVIOUS_PROMPT, None),
    "names+longer+prompt": (describe_names_longer, CLEARER_PROMPT, None),
}
SECOND_CHARS = 2500


# How the candidates are put together (Stage 3):
#   fused      what the app does: law search and example search combined
#   law only   no example search
#   law first  law search in its own order, examples only add the last places
#   no bm25    like fused, but the law search has no keyword half
SEARCHES = ["fused", "law only", "law first", "no bm25"]


class NoExamples:
    def search(self, question):
        return []


def without_keywords(system):
    """The app's law search with the keyword half left out."""
    meaning = system.search.base_retriever.retrievers[0]
    reranker = system.search.base_compressor

    def retrieve(question, top_k=10):
        found = reranker.compress_documents(meaning.invoke(question), question)
        return {
            "best_score": max(doc.metadata["score"] for doc in found),
            "metadatas": [[doc.metadata for doc in found][:top_k]],
        }

    return retrieve


def candidates_for(search, system, question, examples):
    retrieve = system.retrieve
    if search == "no bm25":
        retrieve = without_keywords(system)
    if search == "law only":
        examples = NoExamples()
    found = choose.find_candidates(
        question, retrieve, examples, system.sections, MIN_RELEVANCE
    )
    if search == "law first" and found:
        law = choose.law_search(retrieve, question)
        law = [key for key in law if key in system.sections][: choose.LAW_PLACES]
        found = law + [key for key in found if key not in law]
        found = found[: choose.CANDIDATES]
    return found


class WithoutSections:
    """Example search that does not know some sections."""

    def __init__(self, examples, hidden):
        self.examples = examples
        self.hidden = {tuple(name.split(" ", 1)) for name in hidden}

    def search(self, question):
        found = self.examples.search(question, count=30 + len(self.hidden))
        return [key for key in found if key not in self.hidden][:30]


async def reply_to(client, prompt):
    """The model's reply. An unreadable one counts as choosing nothing here."""
    try:
        return await choose.ask_json(client, CHOOSE_MODEL, prompt, 200)
    except choose.UnreadableReply:
        return {}


async def second_look(client, question, chosen, candidates, sections, extra):
    """Asks again about a short list, with much more of each section shown."""
    added = [key for key in candidates if key not in chosen][:extra]
    short = chosen + added
    if len(short) < 2:
        return chosen
    lines = [
        f"{i}. {sections[key]['title']}\n"
        f"{shorten(sections[key]['text'], SECOND_CHARS)}"
        for i, key in enumerate(short, start=1)
    ]
    prompt = SECOND_PROMPT.format(question=question, candidates="\n\n".join(lines))
    reply = await reply_to(client, prompt)
    number = reply.get("best")
    if not (isinstance(number, int) and 1 <= number <= len(short)):
        return chosen
    best = short[number - 1]
    return [best] + [key for key in chosen if key != best][: choose.MAX_OTHERS]


async def run_variant(client, name, items, sections):
    describe, template, extra = VARIANTS[name]
    rows = []
    for item in items:
        start = time.time()
        candidates = item["candidates"]
        chosen = []
        if candidates:
            lines = [
                f"{i}. {describe(key, sections[key])}"
                for i, key in enumerate(candidates, start=1)
            ]
            prompt = template.format(
                question=item["question"],
                candidates="\n\n".join(lines),
                others=choose.MAX_OTHERS,
            )
            reply = await reply_to(client, prompt)
            numbers = [reply.get("best")]
            if numbers[0] not in (0, None):
                if isinstance(reply.get("others"), list):
                    numbers += reply["others"][: choose.MAX_OTHERS]
                for n in numbers:
                    if isinstance(n, int) and 1 <= n <= len(candidates):
                        if candidates[n - 1] not in chosen:
                            chosen.append(candidates[n - 1])
        if chosen and extra is not None:
            chosen = await second_look(
                client, item["question"], chosen, candidates, sections, extra
            )
        rows.append(
            {
                "question": item["question"],
                "correct": item["correct"],
                "candidates": [f"{a} {n}" for a, n in candidates],
                "chosen": [f"{a} {n}" for a, n in chosen],
                "seconds": time.time() - start,
            }
        )
    return rows


def totals(rows):
    answerable = [r for r in rows if r["correct"]]
    others = [r for r in rows if not r["correct"]]
    return {
        "answerable": len(answerable),
        "correct is a candidate": sum(
            bool(set(r["candidates"]) & set(r["correct"])) for r in answerable
        ),
        "first correct": sum(
            bool(r["chosen"]) and r["chosen"][0] in r["correct"] for r in answerable
        ),
        "correct listed": sum(
            bool(set(r["chosen"]) & set(r["correct"])) for r in answerable
        ),
        "refused correctly": f"{sum(not r['chosen'] for r in others)} of {len(others)}",
        "mean seconds": round(sum(r["seconds"] for r in rows) / len(rows), 2),
    }


async def run(variants, unseen=False, search="fused", basic=False):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with contextlib.redirect_stdout(io.StringIO()):
        system = LegalRAG()
    with open(TRAINING_DIR / "data" / "oos_dev_questions.json", encoding="utf-8") as f:
        outside = json.load(f)["questions"]
    items = dev_questions() + [{"question": q, "correct": []} for q in outside]
    if basic:
        path = TRAINING_DIR / "data" / "selection_basic_dev.json"
        with open(path, encoding="utf-8") as f:
            items = json.load(f)["questions"]
    # Searched once, so that every variant chooses from the same candidates
    for item in items:
        examples = system.examples
        if unseen:
            examples = WithoutSections(system.examples, item["correct"])
        item["candidates"] = candidates_for(
            search, system, item["question"], examples
        )
    async with AsyncOpenAI(base_url=OLLAMA_URL, api_key="local") as client:
        for name in variants:
            rows = await run_variant(client, name, items, system.sections)
            file_name = name if search == "fused" else f"{name} ({search})"
            file_name += " unseen" if unseen else ""
            file_name += " basic.json" if basic else ".json"
            with open(OUTPUT_DIR / file_name, "w", encoding="utf-8") as f:
                json.dump(rows, f, indent=2, ensure_ascii=False)
            print(name, totals(rows), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--variants", nargs="+", default=list(VARIANTS))
    parser.add_argument(
        "--unseen",
        action="store_true",
        help="take away the example questions of each right section",
    )
    parser.add_argument("--search", choices=SEARCHES, default="fused")
    parser.add_argument(
        "--basic",
        action="store_true",
        help="use the plain punishment questions instead",
    )
    args = parser.parse_args()
    asyncio.run(run(args.variants, args.unseen, args.search, args.basic))


if __name__ == "__main__":
    main()
