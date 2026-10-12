"""Turns text into the words that keyword (BM25) search compares."""

import re

# Words too common to say anything about the topic
STOP_WORDS = set(
    """a am an and any are as at be been being but by can could did do does for
    from had has have he her him his how i if in into is it its me my of on or our
    shall she should so such than that the their them then there these they this
    those to us was we were what when where which who whom why will with would you
    your""".split()
)


def stem(word):
    """A light ending rule, so "offences" matches "offence"."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def keywords(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [stem(word) for word in words if word not in STOP_WORDS]
