"""
Cuts each section into pieces ("chunks") that search can read in full.

The length is measured with the embedding model's own tokenizer. A section is
only cut where the law itself starts something new: a sub-section, clause,
proviso, Explanation or Illustration. A long part is cut at the end of a
sentence, then at a semicolon, and only after that at smaller marks. When a list
is cut, its opening words are repeated, so that each chunk keeps the condition
the list belongs to.

Run from the project root:
    python backend/app/create_chunks.py
    python backend/app/finalize_chunks.py
"""

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

from transformers import AutoTokenizer

# So that this file also works when run as a script
sys.path.append(str(Path(__file__).resolve().parent.parent.parent))

from backend.app.files import write_json

INPUT_FILE = Path("backend/data/final/legali_corpus.json")
OUTPUT_FILE = Path("backend/data/final/legali_chunks.json")

TOKENIZER = "BAAI/bge-base-en-v1.5"
# The longest text the trained search model reads (train_search.py)
MAX_TOKENS = 384
SPECIAL_TOKENS = 2  # the tokenizer adds one at each end
MAX_LEAD_TOKENS = 80  # longer opening words are not repeated

# Where the law starts something new. The punctuation in front matters: "(1)"
# after a full stop starts a sub-section, but "sub-section (1)" is a reference.
PARTS = (
    r"(?<=[.;:—–-])\s+(?=\(\d+[A-Z]?\)|\([a-z]{1,2}\)|\([ivxl]+\)|"
    r"Explanation|Illustrations?\b|Provided\b)"
    r"|(?<=; and)\s+(?=\([a-z]{1,4}\))"
    r"|(?<=; or)\s+(?=\([a-z]{1,4}\))"
    r"|\n+"
)
# Tried in this order, each only on a part that is still too long
CUTS = [
    PARTS,
    r"(?<=\.)(?<!No\.)\s+(?=[A-Z])",  # sentences
    r"(?<=;)\s+",
    r"(?<=[:—])\s*(?=\S)",
    r"(?<=,)\s+",
    r"\s+",
]

LIST_ITEM = re.compile(r"^(?:\([a-z]{1,4}\)|\(\d+[A-Z]?\)|Provided\b)")
OPENS_LIST = re.compile(r"(?:[:—]|--|––)$")


@lru_cache(maxsize=1)
def tokenizer():
    return AutoTokenizer.from_pretrained(TOKENIZER)


def count_tokens(text):
    return len(tokenizer().tokenize(text))


def split_text(text, limit, level=0):
    """Parts of the text that each fit in the limit."""
    parts = [part.strip() for part in re.split(CUTS[level], text) if part.strip()]
    result = []
    for part in parts:
        if count_tokens(part) <= limit or level == len(CUTS) - 1:
            result.append(part)
        else:
            result += split_text(part, limit, level + 1)
    return result


def last_clause(text):
    """The opening words of a list: what follows the last full stop or semicolon."""
    return re.split(r"(?<=[.;])\s+", text)[-1]


def chunk_section(title, text):
    """The chunks of one section. Each starts with the title."""
    room = MAX_TOKENS - SPECIAL_TOKENS - count_tokens(title)
    # Leave space for repeated opening words
    parts = split_text(text, room - MAX_LEAD_TOKENS)

    chunks, current, used = [], [], 0
    lead = ""  # opening words of the list being read
    for part in parts:
        size = count_tokens(part)
        if current and used + size > room:
            chunks.append(current)
            current, used = [], 0
            if lead and LIST_ITEM.match(part):
                current, used = [lead], count_tokens(lead)
                if used + size > room:
                    current, used = [], 0
        current.append(part)
        used += size

        if OPENS_LIST.search(part):
            opening = last_clause(part)
            lead = opening if count_tokens(opening) <= MAX_LEAD_TOKENS else ""
        elif not LIST_ITEM.match(part) and part.endswith("."):
            lead = ""  # the list has ended
    if current:
        chunks.append(current)

    return ["\n".join([title] + chunk) for chunk in chunks]


def process_corpus():
    if not INPUT_FILE.exists():
        print(f"Input file {INPUT_FILE} missing.")
        return

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        corpus = json.load(f)

    print(f"Loaded {len(corpus)} sections. Starting chunking...")
    output = []
    for item in corpus:
        for number, text in enumerate(chunk_section(item["title"], item["text"]), 1):
            output.append(
                {
                    "id": f"{item['act']}-{item['number']}-{number}",
                    "act": item["act"],
                    "chapter": item["chapter"],
                    "number": item["number"],
                    "title": item["title"],
                    "chunk_index": number,
                    "text": text,
                }
            )

    write_json(OUTPUT_FILE, output)

    print(f"Generated {len(output)} chunks.")
    print(f"Saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    process_corpus()
