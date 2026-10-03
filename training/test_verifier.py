"""
Measures the summary checker (backend/app/verify.py) on sentences whose right
answer is known without a lawyer:

  supported    a sentence copied from the section                  (should keep)
  other law    a sentence copied from a different section          (should remove)
  amount       a copied sentence with its duration changed         (should remove)
  negated      a copied sentence turned into its opposite          (should remove)
  invented     an added step or result that is not in the section  (should remove)

Copied sentences are easier than real summaries, which use other words. These
figures do not say how often a real summary is wrong.

Run from the project root (Ollama must be running):
    python training/test_verifier.py
The checker's wording was chosen using seed 0. Other seeds give other cases:
    python training/test_verifier.py --seed 1
"""

import argparse
import asyncio
import random
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from openai import AsyncOpenAI

from backend.app import staged, verify
from backend.app.rag import CHOOSE_MODEL
from make_questions import OLLAMA_URL

SAMPLES = 40
INVENTED = [
    "The person must first write a letter to the other side.",
    "A complaint has to be made within one week of the event.",
    "The victim then receives compensation from the court.",
    "The police can seize the person's property immediately.",
    "A lawyer must be present for this to apply.",
]


def make_cases(seed):
    sections = staged.load_sections()
    rng = random.Random(seed)
    usable = []
    for key, section in sections.items():
        if key[1].startswith("First") or not 200 < len(section["text"]) < 2500:
            continue
        sentences = [
            s for s in verify.split_sentences(section["text"])
            if 60 < len(s) < 300 and s.endswith(".") and "Illustration" not in s
        ]  # fmt: skip
        if sentences:
            usable.append((section, sentences))
    timed = [u for u in usable if re.search(r"shall .* (years|months)", " ".join(u[1]))]
    chosen = rng.sample(usable, SAMPLES // 2) + rng.sample(timed, SAMPLES // 2)

    cases = []
    for i, (section, sentences) in enumerate(chosen):
        sentence = sentences[0]
        cases.append(("supported", section, sentence, False))
        other = chosen[(i + 7) % len(chosen)][1][0]
        cases.append(("other law", section, other, True))
        cases.append(("invented", section, INVENTED[i % len(INVENTED)], True))
        for s in sentences:
            changed = re.sub(
                r"\b(one|two|three|five|seven|ten) (years|months)", r"fourteen \2", s
            )
            if changed != s:
                cases.append(("amount", section, changed, True))
                break
        for s in sentences:
            changed = re.sub(r"\b(shall|may) (?!not)", r"\1 not ", s, count=1)
            if changed != s:
                cases.append(("negated", section, changed, True))
                break
    return cases


async def main(seed):
    cases = make_cases(seed)
    counts = {}
    async with AsyncOpenAI(base_url=OLLAMA_URL, api_key="local") as client:
        for kind, section, sentence, bad in cases:
            law = section["text"]
            by_code = bool(verify.rule_problem(sentence, law))
            by_model = False
            if not by_code:
                by_model = bool(
                    await verify.model_rejects(
                        client, CHOOSE_MODEL, [sentence], section["title"], law
                    )
                )
            row = counts.setdefault(kind, {"cases": 0, "code": 0, "model": 0})
            row["cases"] += 1
            row["code"] += by_code
            row["model"] += by_model

    print(f"{'kind':12}{'cases':>7}{'removed':>9}{'by code':>9}{'by model':>10}")
    for kind, row in counts.items():
        removed = row["code"] + row["model"]
        print(
            f"{kind:12}{row['cases']:>7}{removed:>9}"
            f"{row['code']:>9}{row['model']:>10}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0)
    asyncio.run(main(parser.parse_args().seed))
