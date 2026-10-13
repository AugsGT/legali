"""
Finds section numbers written in a question, such as "section 303 of the BNS",
so that they can be looked up directly instead of searched for.

A number is never moved from one law to another: "section 420 IPC" is not
section 420 of anything in this app.
"""

import re

from backend.app import status
from backend.app.prompts import ACT_NAMES

# The names people use for the three laws in the app
OUR_ACTS = [
    ("BNSS", r"BNSS|(?:bharatiya\s+)?nagarik\s+suraksha\s+sanhita"),
    ("BNS", r"BNS|(?:bharatiya\s+)?nyaya\s+sanhita"),
    ("BSA", r"BSA|(?:bharatiya\s+)?sakshya\s+adhiniyam"),
]

# Laws that are not in the app, including the three that were replaced
OTHER_ACTS = re.compile(
    r"\b(?:IPC|Cr\.?P\.?C|CPC|IEA|POCSO|NDPS|RERA|"
    r"penal\s+code|code\s+of\s+criminal\s+procedure|"
    r"criminal\s+procedure\s+code|civil\s+procedure|"
    r"constitution|(?:[A-Za-z]+\s+){0,3}act)\b(?!\s+of\s+(?:theft|violence))",
    re.IGNORECASE,
)
# "act" is also an ordinary word, so a named law needs one of these before it
ORDINARY_ACT = re.compile(
    r"^(?:(?:an?|the|this|that|his|her|their|my|any|such|what|which|of|in|to|"
    r"criminal|wrongful|illegal)\s+)*act$",
    re.IGNORECASE,
)

NUMBER = r"\d{1,3}(?:-?[A-Z](?![A-Za-z]))?(?:\s*\(\w{1,3}\))*"
AFTER_WORD = re.compile(
    rf"(?:\bsections?|\bsecs?\b\.?|\bs\.|\bu/s\.?)\s*"
    rf"({NUMBER}(?:\s*(?:,|and|&|or|vs\.?|versus)\s*{NUMBER}(?![\d,]|\s*(?:years?|months?|days?|hours?|rupees)))*)",
    re.IGNORECASE,
)
ACT_PATTERN = "|".join(f"(?P<{name}>{pattern})" for name, pattern in OUR_ACTS)
ACT_MENTION = re.compile(rf"\b(?:{ACT_PATTERN})\b", re.IGNORECASE)
# "BNSS 144" or "BNS section 303"
ACT_THEN_NUMBER = re.compile(
    rf"\b(?:BNSS|BNS|BSA)\s*(?:,?\s*2023\s*)?(?:section|sec\.?|s\.)?\s*({NUMBER})\b",
    re.IGNORECASE,
)

MAX_SECTIONS = 3


def other_law(question):
    """The name of a law outside the app mentioned in the question, if any."""
    without_ours = ACT_MENTION.sub(" ", question)
    for match in OTHER_ACTS.finditer(without_ours):
        name = " ".join(match.group().split())
        if name.lower().endswith("act"):
            # Only capitalised names such as "Negotiable Instruments Act"
            words = name.split()
            proper = [w for w in words[:-1] if w[0].isupper()]
            if ORDINARY_ACT.match(name) or not (proper and words[-1][0] == "A"):
                continue
        return name
    return ""


def section_numbers(question):
    """Each section number in the question, with where it was written."""
    found = {}
    for pattern in (AFTER_WORD, ACT_THEN_NUMBER):
        for match in pattern.finditer(question):
            for number in re.finditer(NUMBER, match.group(1)):
                position = match.start(1) + number.start()
                # "303(2)" is part of section 303
                found[position] = re.sub(r"\(.*|[\s-]", "", number.group()).upper()
    return sorted(found.items())


def look_up(question, sections):
    """
    Returns (keys, message).
    keys: the sections the question names that exist in the app.
    message: why it cannot be answered. Empty if there is no problem.
    Both are empty when the question names no section number and no outside law.
    """
    keys, message, _, _ = check(question, sections)
    return keys, message


def check(question, sections):
    """
    look_up with two more values: (keys, message, kind, notes).
    kind: the status.py value that goes with the message.
    notes: what was left out although some sections were found.
    """
    numbers = section_numbers(question)
    mentions = [(m.start(), m.lastgroup) for m in ACT_MENTION.finditer(question)]
    outside = other_law(question)
    # BNS, BNSS and BSA each say what happens now the old law is repealed
    if not numbers and re.search(r"\brepeal|\breplace", question, re.IGNORECASE):
        outside = ""
    if outside and not mentions:
        message = (
            "The provided legal material does not contain information to answer "
            f"this query.\n\nThe question refers to {outside}, which is not in this "
            "app. It holds only the Bharatiya Nyaya Sanhita, the Bharatiya Nagarik "
            "Suraksha Sanhita and the Bharatiya Sakshya Adhiniyam (2023). Section "
            "numbers are different in other and older laws."
        )
        return [], message, status.OUT_OF_CORPUS, []
    if not numbers:
        return [], "", "", []
    if outside:
        # Both an outside law and one of ours: unclear which number is whose
        return [], "", "", []

    keys, problems = [], []
    kind = status.NO_MATCH
    for position, number in numbers:
        if mentions:
            act = min(mentions, key=lambda m: abs(m[0] - position))[1]
            if (act, number) in sections:
                if (act, number) not in keys:
                    keys.append((act, number))
            else:
                problems.append(
                    f"There is no section {number} in the {ACT_NAMES[act]}."
                )
        else:
            choices = [
                f"- {ACT_NAMES[act]}: {sections[(act, number)]['title'].rstrip('.')}"
                for act in ACT_NAMES
                if (act, number) in sections
            ]
            if choices:
                kind = status.NEEDS_CLARIFICATION
                problems.append(
                    f"Section {number} exists in more than one place. Please ask "
                    "again with the name of the law:\n" + "\n".join(choices)
                )
            else:
                problems.append(f"None of the three laws has a section {number}.")
    if not keys:
        return [], "\n\n".join(problems), kind, []
    if len(keys) > MAX_SECTIONS:
        left_out = ", ".join(f"{act} {number}" for act, number in keys[MAX_SECTIONS:])
        problems.append(
            f"Only {MAX_SECTIONS} sections are shown at a time. Not shown: {left_out}."
        )
    return keys[:MAX_SECTIONS], "", "", problems
