"""
Follow-up questions such as "is it bailable?". Earlier turns are not sent to the
answering model (it copied them). Instead the earlier question is put in front of
the follow-up, and the user is told that this was done.

Only a short question that plainly points back is treated this way. Anything else
is answered on its own.
"""

import re

MAX_WORDS = 8

TOPIC_WORDS = r"(?:bail|punishment|penalty|fine|arrest|jail)"
PATTERNS = [
    # "is it bailable?", "and is that a crime?"
    r"^(?:and |also |so |then )?(?:is|was) (?:it|that|this)(?: offen[cs]e| crime)? "
    r"(?:an? )?(?:non[- ]?)?"
    r"(?:bailable|cogni[sz]able|compoundable|serious|punishable|crime|offen[cs]e)\b",
    # "who tries this offence?"
    r"\b(?:this|that|the same|such an?) (?:offen[cs]e|crime|section)\b",
    # "what is the punishment for it?"
    r"\b(?:for|of|about|in) (?:it|that|this)(?: one)?$",
    r"\bits (?:punishment|penalty|definition|meaning)\b",
    # "what about bail?"
    rf"^(?:and )?(?:what|how) about (?:the |its )?{TOPIC_WORDS}\b",
    # "and the punishment?", "bailable?"
    rf"^(?:and )?(?:what is |what's )?(?:the )?{TOPIC_WORDS}$",
    r"^(?:and )?(?:non[- ]?)?(?:bailable|cogni[sz]able)$",
]


def is_follow_up(question):
    text = " ".join(question.lower().split()).rstrip(" ?.!")
    if len(text.split()) > MAX_WORDS:
        return False
    return any(re.search(pattern, text) for pattern in PATTERNS)


def resolve(question, history):
    """
    history is a list of {"role", "content"}, oldest first. Returns (the question
    to answer, the earlier question it follows or an empty string).
    """
    if not is_follow_up(question):
        return question, ""
    for message in reversed(history):
        earlier = message["content"].strip()
        if message["role"] == "user" and not is_follow_up(earlier):
            earlier = earlier.rstrip(" ?.!")
            return f"{earlier}: {question}", earlier
    return question, ""
