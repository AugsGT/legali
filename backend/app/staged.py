"""
The staged pipeline (ANSWER_MODE=staged in .env):

1. Understand the question and write searches in legal wording
2. Search with the question and those searches
3. Keep only the sections that really apply
4. Answer from the whole text of those sections

It needs a stronger model than the fine-tuned one, set with STAGED_MODEL.
"""

import asyncio
import json
from pathlib import Path

from backend.app.status import UnreadableReply

CORPUS_FILE = (
    Path(__file__).resolve().parent.parent / "data" / "final" / "legali_corpus.json"
)

SEARCH_COUNT = 3  # searches written by the model
RESULTS_PER_SEARCH = 5
MAX_CANDIDATES = 12
MAX_KEPT = 4

# Character limits, so that the prompts fit in Ollama's default 4096 tokens
CANDIDATE_CHARS = 300
SECTION_CHARS = 1800

UNDERSTAND_PROMPT = """A person asked a legal help service in India:

"{question}"

The service searches three laws: the Bharatiya Nyaya Sanhita (offences), the
Bharatiya Nagarik Suraksha Sanhita (police, magistrates and court procedure) and
the Bharatiya Sakshya Adhiniyam (evidence).

People use words loosely. Work out what legally happened. For example, land
cannot be the subject of theft, so "stole my land" means trespass, dispossession
or a dispute about possession.

Write {count} short search queries in the wording a statute would use. Cover
different angles: the offence, what police or a magistrate can do to prevent or
resolve it, and getting back property or other relief.

Each search is one short sentence about the act or procedure itself. Use the
legal term for an act (such as trespass, cheating or criminal intimidation),
not a description of it. The first search must be about the offence, using that
term. Do not name any law.

Reply in JSON, where both lists hold plain strings:
{{"issues": ["..."], "searches": ["...", "..."]}}"""

FILTER_PROMPT = """A person asked: "{question}"
Legal issues identified: {issues}

Below are sections found by search. Many are not relevant. Choose at most
{count} that really apply to this person's situation, best first. Reject a
section that only shares words with the question, or that applies to a
different kind of property, person or stage of a case. Choose none if none
apply, for example when the question is about a different area of law.

If a section defines an offence matching a legal issue above, choose it first,
even if some of its conditions are not yet known. Then choose the remedies and
procedures.

{candidates}

Reply in JSON: {{"keep": [numbers of the chosen items]}}"""

ANSWER_PROMPT = """You are Legali. Explain to an ordinary person in simple English
which of the provided sections help with their situation.

Rules:
- Use only the provided sections. Do not add other laws, section numbers,
  time limits or authorities. The Indian Penal Code and the Code of Criminal
  Procedure are repealed, so never mention them.
- Do not say an offence was committed or applies unless a provided section
  defines that offence and the person's facts fit it.
- After each legal statement write the citation exactly like [Section 329],
  using only the number, not the SOURCE_ID.
- State the conditions that must be true before a section applies.
- Do not assume facts the person did not say. If a section depends on such a
  fact, write "This applies only if ...".
- Cite after each statement, not in a group at the end.
- If a word the person used is legally wrong, say so politely.

Use these headings:
**What this may involve**
**Provisions that may apply** (for each: what it says and when it applies)
**Limits**
**Practical steps** (only steps that follow from the sections above)"""

NOTICE = (
    "\n\n---\n*This tool covers only the Bharatiya Nyaya Sanhita, the Bharatiya "
    "Nagarik Suraksha Sanhita and the Bharatiya Sakshya Adhiniyam. Civil, "
    "revenue and other laws may also matter and are not included. This is not "
    "legal advice; please check with a lawyer.*"
)


def load_sections():
    with open(CORPUS_FILE, "r", encoding="utf-8") as f:
        corpus = json.load(f)
    return {(item["act"], str(item["number"])): item for item in corpus}


def shorten(text, limit):
    """Cuts text at the last full sentence before the limit."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = cut.rfind(". ")
    if end > limit // 3:
        return cut[: end + 1]
    return cut.rsplit(" ", 1)[0]


async def ask_json(client, model, prompt):
    """Asks for a JSON reply. Returns an empty dictionary if it is not valid."""
    response = await client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=300,
        response_format={"type": "json_object"},
    )
    try:
        reply = json.loads(response.choices[0].message.content)
    except (json.JSONDecodeError, TypeError):
        return {}
    return reply if isinstance(reply, dict) else {}


async def understand(client, model, question):
    prompt = UNDERSTAND_PROMPT.format(question=question, count=SEARCH_COUNT)
    reply = await ask_json(client, model, prompt)
    issues = to_strings(reply.get("issues"))
    searches = to_strings(reply.get("searches"))
    return issues, searches[:SEARCH_COUNT]


def to_strings(items):
    """The model sometimes returns {"query": "..."} where a string was asked."""
    if not isinstance(items, list):
        return []
    strings = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("query") or next(iter(item.values()), "")
        if isinstance(item, str) and item.strip():
            strings.append(item.strip())
    return strings


def find_candidates(retrieve, queries):
    """Takes the best result of every search, then the second best, and so on."""
    results = []
    for query in queries:
        found = retrieve(query, top_k=RESULTS_PER_SEARCH)
        results.append(
            [(m["act"], str(m["section_number"])) for m in found["metadatas"][0]]
        )

    candidates = []
    for rank in range(RESULTS_PER_SEARCH):
        for keys in results:
            if rank < len(keys) and keys[rank] not in candidates:
                candidates.append(keys[rank])
    return candidates[:MAX_CANDIDATES]


async def keep_applicable(client, model, question, issues, candidates, sections):
    lines = []
    for i, key in enumerate(candidates, start=1):
        section = sections[key]
        lines.append(
            f"{i}. {key[0]} section {key[1]}: {section['title']}\n"
            f"{shorten(section['text'], CANDIDATE_CHARS)}"
        )
    prompt = FILTER_PROMPT.format(
        question=question,
        issues="; ".join(issues) or "not identified",
        count=MAX_KEPT,
        candidates="\n\n".join(lines),
    )
    reply = await ask_json(client, model, prompt)

    if not isinstance(reply.get("keep"), list):
        # An unreadable reply is not the same as "no section applies"
        raise UnreadableReply("the model's reply could not be used")
    kept = []
    for number in reply["keep"]:
        if isinstance(number, int) and 1 <= number <= len(candidates):
            if candidates[number - 1] not in kept:
                kept.append(candidates[number - 1])
    return kept[:MAX_KEPT]


async def find_sections(client, model, question, retrieve, sections):
    """
    Steps 1 to 3. Returns the sections that apply, best first, in the same
    format as LegalRAG.retrieve. Each document is the section from its start,
    so that no part is read out of context.
    """
    issues, searches = await understand(client, model, question)
    # The issues are short legal terms, which are useful searches too
    # Searching takes a while, so other requests are not made to wait
    candidates = await asyncio.to_thread(
        find_candidates, retrieve, [question] + issues[:SEARCH_COUNT] + searches
    )
    kept = await keep_applicable(
        client, model, question, issues, candidates, sections
    )

    ids, documents, metadatas = [], [], []
    for act, number in kept:
        section = sections[(act, number)]
        ids.append(f"{act}-{number}")
        documents.append(shorten(section["text"], SECTION_CHARS))
        metadatas.append(
            {
                "act": act,
                "section_number": number,
                "title": section["title"],
                "chapter": section.get("chapter", ""),
            }
        )
    return {
        "ids": [ids],
        "documents": [documents],
        "metadatas": [metadatas],
        "issues": issues,
    }
