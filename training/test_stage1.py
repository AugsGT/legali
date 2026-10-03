"""
Stage 1 regression tests: runs the cases in data/stage1_cases.json through the
app's own answering path with the real search models and language model, and
writes what happened to outputs/stage1/<name>.json and <name>.md.

For each question it records the sections the choosing model was shown, the
sections selected, the final answer, and what the checks removed. Conditions in
"must_say" have to appear ABOVE the quoted law, where a reader will see them.

"Source" compares each quoted section with the text of the official Gazette PDF,
read with a different library (pypdf) from the one that built the law data. It
shows that the quoted words are in the PDF, not that the section is the right
one, and it does not check summaries.

Nothing here has been reviewed by a lawyer.

Run from the project root (Ollama must be running):
    python training/test_stage1.py --name before
"""

import argparse
import asyncio
import contextlib
import io
import json
import os
import re
import sys
from pathlib import Path

os.environ.setdefault("SEARCH_DEVICE", "cpu")

TRAINING_DIR = Path(__file__).resolve().parent
ROOT_DIR = TRAINING_DIR.parent
OUTPUT_DIR = TRAINING_DIR / "outputs" / "stage1"
sys.path.append(str(ROOT_DIR))

from pypdf import PdfReader

from backend.app import choose, rag, verify

GROUPS = ["theft_bail", "lookup", "multi", "outside_law", "no_section"]
PDFS = {"BNS": "bns.pdf", "BNSS": "bnss.pdf", "BSA": "bsa.pdf"}
RUN_WORDS = 6


def name_of(key):
    return f"{key[0]} {key[1]}"


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def pdf_texts():
    """The words of each official PDF, joined, so that line breaks do not matter."""
    texts = {}
    for act, file_name in PDFS.items():
        reader = PdfReader(ROOT_DIR / "backend" / "data" / "official" / file_name)
        pages = "\n".join(page.extract_text() for page in reader.pages)
        texts[act] = "".join(words(pages))
    return texts


def share_in_pdf(text, pdf):
    """
    The share of short word runs of the text that are in the PDF. It is below 1
    even for correct text, because pypdf mixes margin notes into the lines.
    """
    found = words(text)
    runs = [
        "".join(found[i : i + RUN_WORDS])
        for i in range(0, max(1, len(found) - RUN_WORDS + 1))
    ]
    return sum(run in pdf for run in runs) / len(runs)


class Recorder:
    """Notes what the pipeline did, without changing it."""

    def __init__(self):
        self.shown, self.selection, self.checks = [], None, []
        pick, find, check = choose.pick, choose.find_sections, verify.check_summary

        async def record_pick(client, model, question, candidates, *rest):
            chosen = await pick(client, model, question, candidates, *rest)
            self.shown.append(
                {
                    "question": question,
                    "candidates": [name_of(k) for k in candidates],
                    "picked": [name_of(k) for k in chosen],
                }
            )
            return chosen

        async def record_find(*args):
            self.selection = await find(*args)
            return self.selection

        async def record_check(client, model, summary, title, law):
            shown, removed = await check(client, model, summary, title, law)
            self.checks.append(
                {"title": title, "draft": summary, "shown": shown, "removed": removed}
            )
            return shown, removed

        choose.pick = record_pick
        choose.find_sections = record_find
        verify.check_summary = record_check

    def clear(self):
        self.shown, self.selection, self.checks = [], None, []


def judge(case, selected, answer):
    """The reasons a case failed. Empty if it passed."""
    problems = []
    if case.get("refuse"):
        if selected:
            problems.append(f"should be refused, but selected {', '.join(selected)}")
    else:
        missing = [s for s in case["sections"] if s not in selected]
        if missing:
            problems.append(f"missing {', '.join(missing)}")
        allowed = case["sections"] + case.get("also", [])
        if selected and selected[0] not in allowed:
            problems.append(f"first section {selected[0]} is not an expected one")
    # What a reader sees before the long quotation of the law
    above = answer.split("**What the law says:**")[0].lower()
    for phrase in case.get("must_say", []):
        if phrase.lower() not in above:
            problems.append(f'does not say "{phrase}" above the quoted law')
    return problems


async def run_questions(system, client, cases, pdfs):
    recorder = Recorder()
    results = []
    for group in GROUPS:
        for case in cases[group]:
            recorder.clear()
            with contextlib.redirect_stdout(io.StringIO()):
                reply = await system.aquery(case["question"], client=client)
            answer = reply.get("answer", reply.get("error", ""))
            keys = recorder.selection.keys() if recorder.selection else []
            selected = [name_of(k) for k in keys]
            explained = [k for k, _ in recorder.selection.found] if keys else []
            source = {}
            for key in explained:
                text = system.sections[key]["text"]
                source[name_of(key)] = {
                    "quoted_whole": text in answer,
                    "share_in_pdf": round(share_in_pdf(text, pdfs[key[0]]), 3),
                }
            results.append(
                {
                    "group": group,
                    "expected": case,
                    "retrieved": list(recorder.shown),
                    "selected": selected,
                    "answer": answer,
                    "summaries": list(recorder.checks),
                    "source": source,
                    "problems": judge(case, selected, answer),
                }
            )
            print(group, "FAIL" if results[-1]["problems"] else "pass", case["question"])
    return results


async def run_claims(system, client, cases):
    results = []
    for case in cases["unsupported_claims"]:
        section = system.sections[tuple(case["section"].split())]
        law = choose.shorten(section["text"], choose.SECTION_CHARS)
        shown, removed = await verify.check_summary(
            client, rag.CHOOSE_MODEL, case["claim"], section["title"], law
        )
        passed = bool(shown) == case["supported"]
        results.append(
            {
                **case,
                "kept": bool(shown),
                "reason": removed[0][1] if removed else "",
                "passed": passed,
            }
        )
        print("claims", "pass" if passed else "FAIL", case["section"], case["claim"])
    return results


def write_report(path, results, claims):
    lines = ["# Stage 1 test results", ""]
    lines += ["| Group | Passed | Total |", "|---|---|---|"]
    for group in GROUPS:
        rows = [r for r in results if r["group"] == group]
        lines.append(f"| {group} | {sum(not r['problems'] for r in rows)} | {len(rows)} |")
    lines.append(
        f"| unsupported claims | {sum(c['passed'] for c in claims)} | {len(claims)} |"
    )
    lines += ["", "## Summary checker", ""]
    lines += ["| Section | Statement | Should be | Was | Result |", "|---|---|---|---|---|"]
    for c in claims:
        lines.append(
            f"| {c['section']} | {c['claim']} | "
            f"{'kept' if c['supported'] else 'removed'} | "
            f"{'kept' if c['kept'] else 'removed: ' + c['reason']} | "
            f"{'pass' if c['passed'] else '**FAIL**'} |"
        )
    for number, r in enumerate(results, 1):
        case = r["expected"]
        expected = "refusal" if case.get("refuse") else ", ".join(case["sections"])
        lines += [
            "",
            f"## {number}. [{r['group']}] {case['question']}",
            "",
            f"- Result: {'**FAIL**: ' + '; '.join(r['problems']) if r['problems'] else 'pass'}",
            f"- Expected: {expected}",
        ]
        if case.get("must_say"):
            lines.append(f"- Must say above the law: {' / '.join(case['must_say'])}")
        for step in r["retrieved"]:
            lines.append(
                f"- Retrieved for \"{step['question']}\": "
                f"{', '.join(step['candidates']) or 'nothing'} -> model picked "
                f"{', '.join(step['picked']) or 'none'}"
            )
        if not r["retrieved"]:
            lines.append("- Retrieved: no search (looked up or refused by code)")
        lines.append(f"- Selected: {', '.join(r['selected']) or 'none'}")
        for key, s in r["source"].items():
            lines.append(
                f"- Source, {key}: quoted whole: {'yes' if s['quoted_whole'] else 'NO'}; "
                f"word runs found in the official PDF: {s['share_in_pdf']:.0%}"
            )
        for check in r["summaries"]:
            for sentence, reason in check["removed"]:
                lines.append(f"- Removed from summary ({reason}): {sentence}")
        lines += ["", "Final answer:", "", "```text", r["answer"], "```"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def run(name):
    with open(TRAINING_DIR / "data" / "stage1_cases.json", encoding="utf-8") as f:
        cases = json.load(f)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print("Reading the official PDFs...")
    pdfs = pdf_texts()
    with contextlib.redirect_stdout(io.StringIO()):
        system = rag.LegalRAG()
    # Testing must not add to the saved chats
    system.chats = None
    async with rag.new_client() as client:
        system.async_client = client
        problem = await system.llm_problem()
        if problem:
            raise SystemExit(problem)
        claims = await run_claims(system, client, cases)
        results = await run_questions(system, client, cases, pdfs)
    with open(OUTPUT_DIR / f"{name}.json", "w", encoding="utf-8") as f:
        json.dump({"results": results, "claims": claims}, f, indent=2, ensure_ascii=False)
    write_report(OUTPUT_DIR / f"{name}.md", results, claims)
    print(f"Saved {OUTPUT_DIR / name}.md")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True, help="name for the saved results")
    asyncio.run(run(parser.parse_args().name))


if __name__ == "__main__":
    main()
