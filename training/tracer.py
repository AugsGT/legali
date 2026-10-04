"""
Records what the app really did for one question: every search result with its
score, the candidates in the order the model saw them, every prompt and reply,
and the final selection. Nothing is searched a second time.

It works by wrapping the objects the app is given. The app's code is not changed.

    with Tracer(rag, client) as tracer:
        row = await tracer.answer("What is theft?")
"""

import json
import time
from types import SimpleNamespace

from backend.app import choose


def name_of(key):
    return f"{key[0]} {key[1]}"


class Tracer:
    def __init__(self, rag, client):
        self.rag = rag
        self.client = client
        self.events = []
        self.selection = None

    def __enter__(self):
        self.search = self.rag.retrieve
        self.examples = self.rag.examples
        self.pick = choose.pick
        self.find_sections = choose.find_sections
        self.rag.retrieve = self.record_search
        self.rag.examples = SimpleNamespace(search=self.record_examples)
        choose.pick = self.record_pick
        choose.find_sections = self.record_selection
        return self

    def __exit__(self, *problem):
        self.rag.retrieve = self.search
        self.rag.examples = self.examples
        choose.pick = self.pick
        choose.find_sections = self.find_sections

    def record_search(self, query, top_k=10):
        found = self.search(query, top_k=top_k)
        results = [
            {
                "id": chunk_id,
                "section": f"{meta['act']} {meta['section_number']}",
                "score": meta.get("score"),
            }
            for chunk_id, meta in zip(found["ids"][0], found["metadatas"][0])
        ]
        self.events.append(
            {
                "type": "search",
                "query": query,
                "best_score": found["best_score"],
                "results": results,
            }
        )
        return found

    def record_examples(self, question, *args, **options):
        found = self.examples.search(question, *args, **options)
        self.events.append(
            {
                "type": "examples",
                "query": question,
                "sections": [name_of(key) for key in found],
            }
        )
        return found

    async def record_pick(self, client, model, question, candidates, *args):
        event = {
            "type": "choice",
            "question": question,
            "candidates": [name_of(key) for key in candidates],
        }
        self.events.append(event)
        try:
            chosen = await self.pick(client, model, question, candidates, *args)
        except Exception as e:
            event["error"] = type(e).__name__
            raise
        event["chosen"] = [name_of(key) for key in chosen]
        return chosen

    async def record_selection(self, *args):
        self.selection = await self.find_sections(*args)
        return self.selection

    async def create(self, **options):
        """Stands in for client.chat.completions.create."""
        event = {
            "type": "model",
            "model": options["model"],
            "messages": options["messages"],
            "max_tokens": options.get("max_tokens"),
            "temperature": options.get("temperature"),
            "json_expected": "response_format" in options,
        }
        self.events.append(event)
        start = time.time()
        try:
            response = await self.client.chat.completions.create(**options)
        except Exception as e:
            event["error"] = type(e).__name__
            raise
        event["reply"] = response.choices[0].message.content
        event["seconds"] = time.time() - start
        return response

    async def answer(self, question):
        """The answer, made exactly as the web page and the API make it."""
        self.events, self.selection = [], None
        recording = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=self.create))
        )
        text, status, error, first_text = "", "", "", None
        start = time.time()
        async for event in self.rag.answer_events(question, client=recording):
            if "chunk" in event and first_text is None:
                first_text = time.time() - start
            text += event.get("chunk", "")
            status = event.get("status", status)
            error = event.get("error", error)

        found = self.selection.found if self.selection else []
        keys = self.selection.keys() if self.selection else []
        return {
            "question": question,
            "status": status,
            "error": error,
            "chosen": [name_of(key) for key in keys],
            "explained": [name_of(key) for key, _ in found],
            "unanswered": self.selection.unanswered if self.selection else [],
            "failed_parts": self.selection.failed if self.selection else [],
            "answer": text,
            "seconds": time.time() - start,
            "first_text_seconds": first_text,
            "trace": self.events,
        }


def not_json(event):
    """True for a model reply that had to be JSON and is not a JSON object."""
    if not event.get("json_expected") or "reply" not in event:
        return False
    try:
        return not isinstance(json.loads(event["reply"]), dict)
    except (json.JSONDecodeError, TypeError):
        return True
