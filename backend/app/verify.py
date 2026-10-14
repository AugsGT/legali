"""
Checks the plain-words summary against the section it summarises.

1. Rules in code: every duration and amount, and words such as "death" or
   "bailable", must also be in the law.
2. The model is asked which of the remaining sentences the law does not say.

A sentence that fails is removed. If too much fails, no summary is shown. This
lowers the risk of unsupported statements but cannot rule them out.
"""

import json
import re

SMALL = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}  # fmt: skip
SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000, "crore": 10000000}
UNITS = r"years?|months?|weeks?|days?|hours?|rupees|per\s?cent|%|times"

# If the summary uses one of these, the law must use it too
CLAIM_WORDS = [
    r"\bdeath\b",
    r"\blife\b",
    r"\bnon-?bailable\b",
    r"\bbailable\b",
    r"\bnon-?cognizable\b",
    r"\bcognizable\b",
    r"\bwithout (?:a )?warrant\b",
    r"\bcompensation\b",
    r"\bcommunity service\b",
    r"\brigorous\b",
    r"\bsolitary\b",
    r"\bpolice\b",
]

VERIFY_PROMPT = """LAW: {title}
{text}

STATEMENT: {sentence}

Does the law say what the statement says? A statement copied from the law, or one
that says part of it in other words, counts as yes. A statement that adds,
changes or reverses something counts as no.

Reply in JSON: {{"supported": true or false}}"""

MAX_REMOVED_SHARE = 0.5


def to_digits(text):
    """Writes number words as digits: "five thousand" becomes "5000"."""
    words = re.findall(r"\d[\d,]*|[A-Za-z]+|[^A-Za-z\d]+", text)
    result, total, current, seen, gap = [], 0, 0, False, ""
    for word in words:
        lower = word.lower()
        if lower in SMALL:
            current, seen, gap = current + SMALL[lower], True, ""
        elif lower in SCALES and seen:
            if SCALES[lower] == 100:
                current *= 100
            else:
                total, current = total + current * SCALES[lower], 0
            gap = ""
        elif seen and word.strip() in ("", "-"):
            gap += word
        else:
            if seen:
                result.append(str(total + current) + gap)
                total, current, seen, gap = 0, 0, False, ""
            result.append(word.replace(",", "") if word[0].isdigit() else word)
    if seen:
        result.append(str(total + current) + gap)
    return "".join(result)


def amounts(text):
    """Durations and amounts as (number, unit), for example ("3", "year")."""
    text = to_digits(text).lower()
    found = set()
    for number, unit in re.findall(rf"(\d+)[\s-]*({UNITS})", text):
        found.add((number, unit.rstrip("s").replace(" ", "")))
    return found


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(-])|\n+", text.strip())
    return [part.strip(" -*") for part in parts if part.strip(" -*")]


def rule_problem(sentence, law):
    """Why the code rejects a sentence, or an empty string."""
    # Numbers anywhere in the law, so "5000" matches "five thousand rupees"
    law_digits = to_digits(law).lower()
    law_amounts = amounts(law)
    law_numbers = set(re.findall(r"\d+", law_digits))
    for number, unit in amounts(sentence):
        if (number, unit) not in law_amounts and number not in law_numbers:
            return f"{number} {unit} is not in the law"
    for number in re.findall(r"\d+", to_digits(sentence)):
        if len(number) > 1 and number not in law_numbers:
            return f"the number {number} is not in the law"
    for pattern in CLAIM_WORDS:
        match = re.search(pattern, sentence, re.IGNORECASE)
        if match and not re.search(pattern, law, re.IGNORECASE):
            return f'"{match.group()}" is not in the law'
    if re.search(r"\bsection\s+\d", sentence, re.IGNORECASE):
        if not re.search(r"\bsection\s+\d", law, re.IGNORECASE):
            return "names a section number"
    if re.search(r"\b(?:you|your)\b", sentence, re.IGNORECASE):
        return "speaks about the reader"
    if re.search(r"\bthis (?:situation|scenario)\b", sentence, re.IGNORECASE):
        return "judges the reader's case"
    return ""


async def model_rejects(client, model, sentences, title, law):
    """
    Numbers (from 0) of sentences the model says the law does not support. Each
    sentence is asked about on its own: asked about a whole list at once, the
    model also rejected many sentences copied straight from the law.
    """
    rejected = set()
    for i, sentence in enumerate(sentences):
        # The law comes first in the prompt, so Ollama can reuse its reading of it
        prompt = VERIFY_PROMPT.format(title=title, text=law, sentence=sentence)
        response = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=20,
            response_format={"type": "json_object"},
        )
        try:
            supported = json.loads(response.choices[0].message.content)["supported"]
        except (json.JSONDecodeError, TypeError, KeyError):
            # If the check cannot be read, the sentence does not count as checked
            supported = False
        if supported is not True:
            rejected.add(i)
    return rejected


async def check_summary(client, model, summary, title, law):
    """
    Returns (text, removed). text is the part that passed, or an empty string if
    too much failed. removed lists (sentence, reason).
    """
    sentences = split_sentences(summary)
    # A cut-off last sentence cannot be checked
    if sentences and not sentences[-1].endswith((".", "!", "?", '"', "”", ")")):
        sentences = sentences[:-1]
    if not sentences:
        return "", []

    removed, kept = [], []
    for sentence in sentences:
        reason = rule_problem(sentence, law)
        if reason:
            removed.append((sentence, reason))
        else:
            kept.append(sentence)

    if kept:
        rejected = await model_rejects(client, model, kept, title, law)
        removed += [
            (s, "not supported by the law") for i, s in enumerate(kept) if i in rejected
        ]
        kept = [s for i, s in enumerate(kept) if i not in rejected]

    if len(removed) > MAX_REMOVED_SHARE * len(sentences):
        return "", removed
    return " ".join(kept), removed
