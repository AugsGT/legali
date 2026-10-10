"""
The search-and-choose pipeline (ANSWER_MODE=choose in .env):

1. If the question names section numbers, look them up (references.py)
2. Otherwise search the law, and also look for similar example questions
3. A larger model reads about ten candidate sections and picks the one that fits.
   A question with several parts is also picked for part by part.
4. The code quotes each section's whole text. Only with SUMMARY_MODE=unverified
   in .env does the model then explain it in plain words; verify.py removes some
   wrong sentences but cannot show that an explanation is right.

The code, not the model, writes the section numbers and quotes the law, so the
answer can never cite a section that was not found.

Whether an offence is bailable or cognizable, and which court tries it, comes
from the table in the BNSS First Schedule. The code copies those lines, and the
model writes no summary for such a question.
"""

import asyncio
import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from openai import InternalServerError, OpenAIError
from sentence_transformers import SentenceTransformer

from backend.app import references, status, verify
from backend.app.prompts import expand_act_name
from backend.app.staged import shorten
from backend.app.status import UnreadableReply

QUESTION_DIR = Path(__file__).resolve().parent.parent.parent / "training" / "data"
# Compares a question with example questions. The untrained model did this best.
EXAMPLE_MODEL = "BAAI/bge-base-en-v1.5"
PREFIX = "Represent this sentence for searching relevant passages: "

CANDIDATES = 10
# How much a place in the example search counts, next to the law search, and how
# many candidates are always the law search's (chosen on dev questions)
EXAMPLE_WEIGHT = 0.7
LAW_PLACES = 9
MAX_OTHERS = 2  # related sections listed under the answer
MAX_PARTS = 3  # sections explained for a question with several parts
READ_ATTEMPTS = 2  # how often a reply is asked for before giving up

# Character limits, so that the prompts fit in the model's context. A section is
# read almost whole, because its punishment or remedy is often near the end.
# Ten candidates of 900 characters fit; 500 picked worse on the dev questions
CANDIDATE_CHARS = 900
SECTION_CHARS = 9000

CHOOSE_PROMPT = """A person in India asked a legal help service:

"{question}"

The service only holds three laws: offences and their punishment, police and
court procedure (including land possession disputes and maintenance), and
evidence. Below are sections found by search. Most of them do not fit.

{candidates}

Pick the ONE section that answers this person best.
- If they describe something that happened, pick the section for that act. Check
  its conditions against the facts: who did it, to whom, with what, and how.
- Prefer the most exact section over a general one.
- If they ask what they, the police or a court can do, pick the procedure.
- If the question belongs to another area of law, or no section fits, pick 0.

Reply in JSON, in this order:
{{"facts": "what the person is asking, in one sentence",
 "best": number of the best section, or 0,
 "others": [numbers of up to {others} other sections that also help]}}"""

# Words that ask for something only the offence table says
TABLE_WORDS = re.compile(
    r"\b(non[- ]?)?(bailable|cogni[sz]able|triable)\b", re.IGNORECASE
)
# "Which court tries theft?" is also answered by the table, if it names a listed
# offence. Otherwise it is searched like any other question.
COURT_WORDS = re.compile(
    r"\b(?:which|what) court\b.*\b(?:try|tries|tried|hears?|heard)\b", re.IGNORECASE
)
# Words that on their own do not name any particular act
GENERAL_WORDS = re.compile(
    r"\b(an?|the|any|offen[cs]es?|cases?|crimes?|bail|police)\b|[^a-z]",
    re.IGNORECASE,
)

# The list of the kinds of punishment (death, imprisonment, fine and so on). It
# was often chosen for "punishment for theft", which it says nothing about. It is
# dropped from the choice afterwards, so the model sees the same candidates.
PUNISHMENT_LIST = ("BNS", "4")
ABOUT_THE_LIST = re.compile(
    r"\b(?:kinds?|types?|forms?|list) of punishments?\b|\bcommunity service\b|"
    r"\bwhat (?:are the )?punishments\b",
    re.IGNORECASE,
)

# Asked without any sections in view. With them, the model took a general
# question ("what can police do in such a case?") to be about one of them. It
# also copied example acts into its reply, so the prompt gives none.
ACT_PROMPT = """A person asked: "{question}"

Does the question name a particular wrong act that someone may be punished for?
Words such as "offence", "case", "crime", "bail" or "police" do not name a
particular act. What the police or a court does is not a wrong act.

Reply in JSON: {{"act": "the words of the question that name the act, or none"}}"""

OFFENCE_PROMPT = """A person in India asked a legal help service:

"{question}"

Below are offences found by search.

{candidates}

Pick the ONE offence that covers the act the person is asking about. The law may
use other words for it than the person did.
- Prefer the basic offence over a special or more serious form of it, unless the
  question mentions what makes it special.
- If none of these offences covers that act, pick 0.

Reply in JSON, in this order:
{{"facts": "the act the person is asking about",
 "best": number of that offence, or 0,
 "others": [numbers of up to {others} closely related offences]}}"""

# Only questions with one of these are checked for several parts
MAY_HAVE_PARTS = re.compile(r"\band\b|\balso\b|,\s*or\b|\?.+\?", re.IGNORECASE)

SPLIT_PROMPT = """A person asked a legal help service:

"{question}"

How many separate legal things do they want to know? If there is more than one,
rewrite each as its own short question. Each must make sense alone, so repeat the
facts it needs. Do not add anything they did not ask. If they ask only one thing,
give an empty list.

Reply in JSON: {{"questions": ["...", "..."]}}"""

# What the choosing model is told about one part. A part alone can lose its
# subject ("who can file a complaint about it?").
PART_NOTE = '{part} (This is one part of a longer question: "{whole}")'

# The model only puts the law in simple words. When it was asked to apply the law
# to the person, it mixed up who did what and invented steps to take.
EXPLAIN_PROMPT = """Put a rule from Indian law into simple English.

THE RULE: {title}
{text}

A reader wants to know about this: "{question}"

Write at most 120 words saying what the rule says, starting with the part that
matters for the reader.
- Write only about the people the rule itself mentions, for example "a person".
  Never write "you" or "your".
- Do not say whether the rule applies to the reader and do not give advice.
- Use the reader's question only to decide which part of the rule comes first.
  Say nothing about anything in the question that the rule does not mention, and
  do not add the reader's facts to the rule.
- Add nothing that is not in the rule. In particular, do not add what the police
  or a court may do next, and stop when the rule has been said.
- Give any punishment, time limit or condition exactly as the rule states it.
- Do not write any section number."""

REFUSAL = (
    "The provided legal material does not contain information to answer this query."
    "\n\nThis app only covers offences, police and court procedure, and evidence. "
    "A lawyer or your District Legal Services Authority can help with other matters."
)

NO_SUMMARY = (
    "(No plain-words explanation is shown, because it did not pass the automatic "
    "check against the law. Please read the law above.)"
)

SUMMARY_HEADING = (
    "**Computer-written explanation (not checked by a person; it may be wrong or "
    "leave out conditions. Only the law above counts):**"
)

# What the quoted text is and how far it has been checked. Change the date only
# after backend/app/check_corpus.py has passed on a new corpus.
COVERAGE = (
    "Source: Gazette of India, 25 December 2023. Later amendments and corrections, "
    "and whether each provision is in force, have not been checked. The text was "
    "compared with the Gazette by program on 30 November 2026; no lawyer has "
    "reviewed it."
)

PARTS_NOT_CHECKED = (
    "It could not be checked whether this question asks several things. If it does,"
    " please ask each on its own."
)

NOTICE = (
    "\n\n---\nA computer found this law, and it may be the wrong one for your case. "
    "Finding a section does not mean that it applies to you. Read the quoted law, "
    "and check with a lawyer before acting.\n\n" + COVERAGE
)


@dataclass
class Selection:
    """What was chosen for a question."""

    found: list = field(default_factory=list)  # (section key, question it answers)
    related: list = field(default_factory=list)  # only listed by title
    unanswered: list = field(default_factory=list)  # parts with no section
    message: str = ""  # shown instead of the usual refusal
    reason: str = status.NO_MATCH  # why nothing was found (status.py)
    failed: list = field(default_factory=list)  # parts that could not be checked
    notes: list = field(default_factory=list)  # other things left out

    def keys(self):
        return [key for key, _ in self.found] + self.related

    @property
    def status(self):
        if not self.found:
            return self.reason
        if self.unanswered or self.failed or self.notes:
            return status.PARTIAL
        return status.ANSWERED


class ExampleIndex:
    """Finds the sections that answered similar questions."""

    def __init__(self):
        examples = []
        with open(QUESTION_DIR / "everyday_train.json", "r", encoding="utf-8") as f:
            for item in json.load(f):
                examples.append((item["question"], (item["act"], str(item["number"]))))
        with open(QUESTION_DIR / "plain_questions.json", "r", encoding="utf-8") as f:
            for problem in json.load(f):
                section = tuple(problem["section"].split())
                examples += [(question, section) for question in problem["train"]]

        self.sections = [section for _, section in examples]
        # The model is used by one request at a time
        self.lock = threading.Lock()
        self.model = SentenceTransformer(EXAMPLE_MODEL, device="cpu")
        self.vectors = self.model.encode(
            [PREFIX + question for question, _ in examples],
            normalize_embeddings=True,
            batch_size=32,
        )

    def search(self, question, count=30):
        with self.lock:
            vector = self.model.encode(PREFIX + question, normalize_embeddings=True)
        found = []
        for i in (self.vectors @ vector).argsort()[::-1]:
            if self.sections[i] not in found:
                found.append(self.sections[i])
            if len(found) == count:
                break
        return found


def law_search(retrieve, question, min_relevance=None):
    """
    The app's own search, as a list of sections without repeats. Empty if even the
    best result scores below min_relevance.
    """
    found = retrieve(question, top_k=30)
    # A working index always returns something, so nothing at all is a fault
    if not found["metadatas"][0]:
        raise RuntimeError("the search returned nothing")
    if min_relevance is not None and found["best_score"] < min_relevance:
        return []
    sections = []
    for meta in found["metadatas"][0]:
        key = (meta["act"], str(meta["section_number"]))
        # Table entries are left out here. The table lines of the chosen offence
        # are added to the answer by table_lines.
        if not key[1].startswith("First Schedule") and key not in sections:
            sections.append(key)
    return sections


def combine(law, examples):
    """Both lists as one, best first: sections near the top of either list."""
    scores = {}
    for weight, ranking in ((1, law), (EXAMPLE_WEIGHT, examples)):
        for rank, key in enumerate(ranking):
            scores[key] = scores.get(key, 0) + weight / (10 + rank)
    return sorted(scores, key=scores.get, reverse=True)


def find_candidates(question, retrieve, examples, sections, min_relevance=None):
    """
    The sections the choosing step gets to see, best first. Example search only
    knows sections that have example questions, so it must not crowd out the law
    search: the law search's first LAW_PLACES are always included. Empty if the
    question is too far from anything in the law (see law_search).
    """
    law = law_search(retrieve, question, min_relevance)
    law = [key for key in law if key in sections]
    if not law:
        return []
    similar = [key for key in examples.search(question) if key in sections]
    ranked = combine(law, similar)

    kept = set(law[:LAW_PLACES])
    others = [key for key in ranked if key not in kept]
    kept.update(others[: CANDIDATES - len(kept)])
    return [key for key in ranked if key in kept]


def table_key(key):
    """Where the offence table entry for a BNS section is kept."""
    return ("BNSS", f"First Schedule (BNS {key[1]})")


def has_table(key, sections):
    return key[0] == "BNS" and table_key(key) in sections


def asks_the_table(question):
    return bool(TABLE_WORDS.search(question) or COURT_WORDS.search(question))


def table_conditions(key, sections):
    """
    Some table rows hold only under conditions that the row does not state: theft
    of less than 5,000 rupees is bailable, but the section also asks for a first
    conviction and return of the property. The section's own words are quoted.
    """
    rows = sections[table_key(key)]["rows"]
    if not any(row["offence"].startswith("Where value") for row in rows):
        return ""
    provisos = re.findall(r"Provided that[^.]*\.", sections[key]["text"])
    return "".join(
        f"\nThe row for a lower value depends on this part of section {key[1]}: "
        f"“{proviso}”"
        for proviso in provisos
    )


def table_lines(key, sections):
    """The table's rows for one offence, copied by the code."""
    lines = []
    for row in sections[table_key(key)]["rows"]:
        # The punishment column is left out. It does not always match the section
        # (for theft it shows only the punishment for a repeat offence).
        lines.append(
            f"- {row['offence'].rstrip('.')}: {row['cognizable'].rstrip('.')}. "
            f"{row['bailable'].rstrip('.')}. Tried by: {row['court'].rstrip('.')}."
        )
    return "\n".join(lines)


async def ask_json(client, model, prompt, max_tokens, valid=lambda reply: True):
    """
    The model's reply as a dictionary. It is asked again if the reply is not JSON
    or valid(reply) is false, and then UnreadableReply is raised.
    """
    for _ in range(READ_ATTEMPTS):
        response = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        try:
            reply = json.loads(response.choices[0].message.content)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(reply, dict) and valid(reply):
            return reply
    raise UnreadableReply("the model's reply could not be used")


def as_number(value):
    """A whole number from a reply, also if written as "2". None otherwise."""
    if isinstance(value, str) and value.strip().isdecimal():
        return int(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def chosen_numbers(reply):
    """The candidate numbers in a choosing reply, the best one first."""
    others = reply.get("others")
    others = others[:MAX_OTHERS] if isinstance(others, list) else []
    return [as_number(value) for value in [reply.get("best")] + others]


def describe(section):
    """
    A candidate as the choosing model sees it. Adding the Act name and section
    number helped when similar example questions existed and hurt when they did
    not, so they are left out (training/test_selection.py).
    """
    return f"{section['title']}\n{shorten(section['text'], CANDIDATE_CHARS)}"


async def pick(client, model, question, candidates, sections, template=CHOOSE_PROMPT):
    """Returns the chosen sections, best first. Empty if none fits."""
    if not candidates:
        return []
    lines = [
        f"{i}. {describe(sections[key])}"
        for i, key in enumerate(candidates, start=1)
    ]
    prompt = template.format(
        question=question, candidates="\n\n".join(lines), others=MAX_OTHERS
    )
    in_list = range(1, len(candidates) + 1)

    def valid(reply):
        # Either "none fits" (0), or at least one number that is in the list
        numbers = chosen_numbers(reply)
        if numbers[0] is None:
            return False
        return numbers[0] == 0 or any(number in in_list for number in numbers)

    reply = await ask_json(client, model, prompt, 200, valid)
    numbers = chosen_numbers(reply)
    if numbers[0] == 0:
        return []

    chosen = []
    for number in numbers:
        if number in in_list:
            if candidates[number - 1] not in chosen:
                chosen.append(candidates[number - 1])
    if not ABOUT_THE_LIST.search(question):
        chosen = [key for key in chosen if key != PUNISHMENT_LIST]
    return chosen


async def named_act(client, model, question):
    """The act the question is about, or an empty string if it names none."""
    reply = await ask_json(
        client,
        model,
        ACT_PROMPT.format(question=question),
        60,
        lambda reply: "act" in reply,
    )
    act = str(reply.get("act") or "").strip()
    if act.lower() == "none" or not GENERAL_WORDS.sub("", TABLE_WORDS.sub("", act)):
        return ""
    return act


def find_offences(act, retrieve, examples, sections):
    """Offences listed in the First Schedule that search finds for an act."""
    ranking = combine(law_search(retrieve, act), examples.search(act))
    return [key for key in ranking if has_table(key, sections)][:CANDIDATES]


async def find_one(
    client, model, question, retrieve, examples, sections, min_relevance=None,
    whole=None,
):  # fmt: skip
    """
    The sections for a single question, best first. For one part of a longer
    question, whole is that question: the search uses only the part, and the
    choosing model also sees the whole.
    """
    if asks_the_table(question):
        act = await named_act(client, model, question)
        if act:
            # Search for the act itself. Words like "bailable" lead to bail
            # procedure. If no offence matches, refusing is safer than answering
            # with bail procedure, which says nothing about this act.
            # Searching takes a while, so other requests are not made to wait
            offences = await asyncio.to_thread(
                find_offences, act, retrieve, examples, sections
            )
            chosen = await pick(
                client, model, question, offences, sections, OFFENCE_PROMPT
            )
            if chosen or TABLE_WORDS.search(question):
                return chosen

    candidates = await asyncio.to_thread(
        find_candidates, question, retrieve, examples, sections, min_relevance
    )
    if whole:
        told = PART_NOTE.format(part=question, whole=whole)
        try:
            return await pick(client, model, told, candidates, sections)
        except InternalServerError:
            # The local model sometimes gets stuck repeating itself with the
            # longer text. It is then asked about the part alone.
            pass
    return await pick(client, model, question, candidates, sections)


async def split_question(client, model, question):
    """The separate questions inside one question. Empty if there is only one."""
    if not MAY_HAVE_PARTS.search(question):
        return []
    reply = await ask_json(
        client,
        model,
        SPLIT_PROMPT.format(question=question),
        200,
        lambda reply: isinstance(reply.get("questions"), list),
    )
    parts = reply["questions"]
    parts = [p.strip() for p in parts if isinstance(p, str) and p.strip()]
    return parts[:MAX_PARTS] if len(parts) > 1 else []


async def find_sections(
    client, model, question, retrieve, examples, sections, min_relevance=None
):
    """Steps 1 to 3. Returns a Selection."""
    named, message, reason, notes = references.check(question, sections)
    if named:
        return Selection(found=[(key, question) for key in named], notes=notes)
    if message:
        return Selection(message=message, reason=reason)

    search = (retrieve, examples, sections, min_relevance)
    chosen = await find_one(client, model, question, *search)
    selection = Selection()

    # With several parts, each part's own section is explained. The one chosen for
    # the whole question is only used if no part finds a section.
    try:
        parts = await split_question(client, model, question)
    except (UnreadableReply, InternalServerError):
        parts = []
        selection.notes.append(PARTS_NOT_CHECKED)
    for part in parts:
        try:
            answers = await find_one(client, model, part, *search, whole=question)
        except (UnreadableReply, InternalServerError):
            selection.failed.append(part)
            continue
        if not answers:
            selection.unanswered.append(part)
        elif answers[0] not in [key for key, _ in selection.found]:
            if len(selection.found) < MAX_PARTS:
                selection.found.append((answers[0], part))

    if not selection.found and chosen:
        selection.found.append((chosen[0], question))
    if not selection.found:
        if selection.failed:
            # Not "no section fits": some of the question was never checked
            raise UnreadableReply("no part of the question could be checked")
        return Selection()
    explained = [key for key, _ in selection.found]
    selection.related = [key for key in chosen if key not in explained][:MAX_OTHERS]
    return selection


def citations(selection, sections):
    """The sources shown under the answer, including any table that was used."""
    keys = []
    for key, _ in selection.found:
        keys.append(key)
        if has_table(key, sections):
            keys.append(table_key(key))
    keys += selection.related
    return [citation(key, sections[key]) for key in keys]


def citation(key, section):
    return {
        "act": expand_act_name(key[0]),
        "section": key[1],
        "chapter": section.get("chapter", "").replace("CHAPTER", "").strip(),
        "text": section["text"][:250] + "...",
        "id": f"{key[0]}-{key[1]}",
    }


async def summarise(client, model, question, section):
    title = section["title"].rstrip(".")
    prompt = EXPLAIN_PROMPT.format(
        question=question,
        title=title,
        text=shorten(section["text"], SECTION_CHARS),
    )
    response = await client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=250,
    )
    return response.choices[0].message.content or ""


async def stream_section(client, model, question, key, sections, checks, summaries):
    """
    One section: heading, table lines and the whole law. With summaries, an
    explanation follows. The law is sent before the model is asked anything.
    """
    section = sections[key]
    title = section["title"].rstrip(".")
    yield f"**{title}** [Section {key[1]}] of the {expand_act_name(key[0])}"

    table = ""
    if has_table(key, sections):
        table = (
            "\n\n**Bail and arrest (BNSS First Schedule):**\n"
            + table_lines(key, sections)
            + table_conditions(key, sections)
        )

    yield table
    # Quoted whole: punishments and exceptions are often at the end
    yield f"\n\n**What the law says:**\n{section['text']}"

    # For a bail or arrest question the table is the answer, so the model is not
    # asked to put it in words
    if summaries and not (table and asks_the_table(question)):
        try:
            summary = await summarise(client, model, question, section)
            # Sentences that fail the check are removed
            checked, removed = await verify.check_summary(
                client, model, summary, title,
                shorten(section["text"], SECTION_CHARS),
            )  # fmt: skip
        except OpenAIError:
            # The law has already been quoted without the model
            summary, checked, removed = "", "", []
        if checks is not None:
            checks.append(
                {"section": key, "draft": summary, "shown": checked, "removed": removed}
            )
        if checked:
            yield f"\n\n{SUMMARY_HEADING}\n{checked}"
        else:
            yield f"\n\n{NO_SUMMARY}"


async def stream_answer(
    client, model, question, selection, sections, checks=None, summaries=False
):
    """
    Step 4. Yields the answer piece by piece. summaries adds the model's
    explanations (SUMMARY_MODE). If a list is given as checks, what the checking
    step did is added to it (used for testing).
    """
    if not selection.found:
        yield selection.message or REFUSAL
        return

    for i, (key, part) in enumerate(selection.found):
        if i > 0:
            yield "\n\n---\n"
        pieces = stream_section(
            client, model, part, key, sections, checks, summaries
        )
        async for piece in pieces:
            yield piece

    if selection.related:
        yield "\n\n**Also found by search (text not shown, ask for the section):**"
        for other in selection.related:
            yield (
                f"\n- {sections[other]['title'].rstrip('.')} [Section {other[1]}] "
                f"of the {expand_act_name(other[0])}"
            )
    if selection.unanswered:
        yield "\n\n**No section was found for:**"
        for part in selection.unanswered:
            yield f"\n- {part}"
    if selection.failed:
        yield "\n\n**Could not be checked (please ask this on its own):**"
        for part in selection.failed:
            yield f"\n- {part}"
    for note in selection.notes:
        yield f"\n\n**Note:** {note}"
    yield NOTICE
