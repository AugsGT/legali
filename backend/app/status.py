"""
How a question ended. A failure of the app or the model is never reported as
"the law does not cover this".
"""

ANSWERED = "answered"
PARTIAL = "partial"  # some of the question has no section, or could not be checked
NO_MATCH = "no_match"  # search or the model found no section that fits
OUT_OF_CORPUS = "out_of_corpus"  # the question names a law that is not in the app
NEEDS_CLARIFICATION = "needs_clarification"  # which law does the number belong to?
SYSTEM_ERROR = "system_error"  # something failed: unreadable reply, search, a bug
MODEL_UNAVAILABLE = "model_unavailable"  # the model cannot be reached


class UnreadableReply(Exception):
    """The model answered, but not in a form the code can use."""
