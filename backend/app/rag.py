import asyncio
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

import chromadb
from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    AsyncOpenAI,
    AuthenticationError,
    NotFoundError,
    OpenAIError,
)
from sentence_transformers import SentenceTransformer

from backend.app import choose, followups, staged, status
from backend.app.chat_store import ChatStore
from backend.app.prompts import (
    build_context_block,
    build_user_prompt,
    choose_system_prompt,
    expand_act_name,
)
from backend.app.status import UnreadableReply

load_dotenv()  # Load .env

# Config (paths are relative to the backend folder, so the app runs from anywhere)
BACKEND_DIR = Path(__file__).resolve().parent.parent
DB_DIR = BACKEND_DIR / "data" / "chroma_db"
# Saved chats. CHAT_DB_PATH moves them, for example into a Docker volume
SQLITE_DB_PATH = Path(os.getenv("CHAT_DB_PATH") or BACKEND_DIR / "data" / "legali.db")
# Search models. .env can point these at trained ones (training/README.md).
# The collection must be built with the same embedding model (ingest.py).
COLLECTION_NAME = os.getenv("COLLECTION_NAME") or "legali_corpus"


def model_setting(name, default):
    """A model name from .env. A folder in the project works from anywhere."""
    value = os.getenv(name) or default
    folder = BACKEND_DIR.parent / value
    return str(folder) if folder.is_dir() else value


EMBEDDING_NAME = os.getenv("EMBEDDING_MODEL") or "BAAI/bge-base-en-v1.5"
EMBEDDING_MODEL = model_setting("EMBEDDING_MODEL", "BAAI/bge-base-en-v1.5")
RERANKER_MODEL = model_setting("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")

# LLM Config. Defaults to OpenRouter. For a local model served by Ollama set
# LLM_BASE_URL=http://localhost:11434/v1 and LLM_MODEL=legali in .env
OPENROUTER_URL = "https://openrouter.ai/api/v1"
LLM_BASE_URL = os.getenv("LLM_BASE_URL") or OPENROUTER_URL
LLM_MODEL = os.getenv("LLM_MODEL") or "google/gemini-2.5-flash"
USE_OPENROUTER = LLM_BASE_URL == OPENROUTER_URL
QUERY_EXPANSION = os.getenv("QUERY_EXPANSION", "true").lower() == "true"
TOP_K = int(os.getenv("RAG_TOP_K") or 10)
# "direct": search, then one model answers (the fine-tuned model).
# "choose": see choose.py
# "staged": see staged.py
ANSWER_MODE = os.getenv("ANSWER_MODE", "direct").lower()
STAGED_MODEL = os.getenv("STAGED_MODEL") or LLM_MODEL
CHOOSE_MODEL = os.getenv("CHOOSE_MODEL") or "qwen2.5:7b-instruct"
# "cpu" keeps the search models off the graphics card, which a larger answering
# model needs. Empty means use the graphics card if there is one.
SEARCH_DEVICE = os.getenv("SEARCH_DEVICE") or (
    "cpu" if ANSWER_MODE == "choose" else None
)
# "off": the choose mode quotes the law and adds no explanation of its own.
# "unverified": it also shows the model's explanation, marked as unchecked. No
# explanation has passed a legal review, so do not turn this on for the public.
SUMMARY_MODE = (os.getenv("SUMMARY_MODE") or "off").lower()
# Shown above answers that a model writes itself (the direct and staged modes)
GENERATED_WARNING = (
    "**Computer-written answer. It has not been checked, may be wrong, and is not "
    "legal advice. Read the law itself before relying on it.**\n\n"
)
MAX_SCHEDULE_CHUNKS = 2  # So the offence table does not push out the law itself
# A question whose best reranker score is below this is refused without asking the
# choosing model. The value belongs to one reranker (training/test_threshold.py),
# so it is set in .env next to it. Empty turns it off.
MIN_RELEVANCE = (
    float(os.getenv("MIN_RELEVANCE")) if os.getenv("MIN_RELEVANCE") else None
)

FALLBACK_MODELS = [  # Only used with OpenRouter, if the primary model fails
    "qwen/qwen3-coder:free",                      # User's Favorite
    "liquid/lfm-2.5-1.2b-instruct:free",          # Validated 200 OK!
    "mistralai/mistral-small-3.1-24b-instruct:free", # Validated Online
    "meta-llama/llama-3.2-3b-instruct:free",      # Standard
    "qwen/qwen-2.5-coder-32b-instruct:free",     # Backup
]
MODELS = [LLM_MODEL] + (FALLBACK_MODELS if USE_OPENROUTER else [])
# The model that writes answers in the selected mode
ANSWER_MODEL = {"choose": CHOOSE_MODEL, "staged": STAGED_MODEL}.get(
    ANSWER_MODE, LLM_MODEL
)
# Seconds to wait for the language model before giving up
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT") or 120)
# Questions can be personal, so their text is only logged if this is turned on
LOG_QUESTIONS = os.getenv("LOG_QUESTIONS", "false").lower() == "true"
# Chats are stored unencrypted in backend/data/legali.db. "false" stores nothing,
# and follow-up questions and reloading the page then forget earlier turns.
SAVE_CHATS = os.getenv("SAVE_CHATS", "true").lower() == "true"
LOG_FILE = BACKEND_DIR / "logs" / "audit.log"

NO_ANSWER = (
    "The provided legal material does not contain information to answer this query."
)
LLM_ERROR = (
    "The language model did not answer. Check that it is running, then try again."
)
MODEL_ERROR = "The language model failed while answering. Please try again."
UNREADABLE_ERROR = (
    "The language model's reply could not be used, so the question was not answered."
    " This does not mean that no law applies. Please try again, perhaps in other"
    " words."
)
SEARCH_ERROR = "The question could not be answered because of an internal error."
# The model cannot be reached or does not exist, as opposed to failing on a request
UNAVAILABLE = (APIConnectionError, NotFoundError, AuthenticationError)

# Setup Logging
logger = logging.getLogger("LEGALI")
logger.setLevel(logging.INFO)
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
formatter = logging.Formatter('%(asctime)s [%(levelname)s] [TRACE_ID:%(trace_id)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

async def analyze_query_for_filters(query, client, model_id):
    prompt = f"""SYSTEM PROMPT: You are an expert Indian Criminal Law Triage Agent.
        Your goal is to bridge the lexical gap between civilian language and precise legal terminology for the Bharatiya Nyaya Sanhita (BNS), Bharatiya Nagarik Suraksha Sanhita (BNSS), and Bharatiya Sakshya Adhiniyam (BSA).

        RULES FOR EXPANDED QUERY:
        1. Translate civilian situational queries into specific legal charges (e.g., "car crash" -> "rash driving BNS", "fight" -> "voluntarily causing hurt BNS", "stole" -> "theft BNS", "fake document" -> "forgery BNS").
        2. Generate complete, highly descriptive sentences incorporating synonyms, legal jargon, and specific anticipated Section names or keywords.
        3. DO NOT just output a list of keywords. The expanded queries must retain the semantic intent of the original question.
        4. Generate exactly 3 distinct search variations to maximize retrieval recall.
        5. CRITICAL MAPPING: If a user asks for the definition of a "minor" in a criminal context, YOU MUST map it to "child under section 2". (e.g., "definition of a child under section 2 of BNS or POCSO").
        6. CRITICAL TRIAGE RULE: If the user describes a real-world situation or event (e.g., "my car crashed"), you MUST act as a prosecutor. Translate their story into formal criminal charges AND explicitly append the phrase "under Bharatiya Nyaya Sanhita" to Query 2 to ensure penal codes are retrieved alongside civil/motor acts.
        Example Query 2: "rash and negligent driving criminal liability under Bharatiya Nyaya Sanhita"
Analyze the user's legal query: "{query}"
Task 1: Identify if a specific Indian Act is mentioned. Options: ['BNS', 'BNSS', 'BSA', 'IT Act', 'POCSO']. If none, use "ALL".
Task 2: Generate 3 distinct search queries. 
CRITICAL RULE: In Indian Criminal Law (BNS/POCSO), the term "minor" is legally defined under the term "child" (Section 2). If the user asks for the definition of a "minor", Query 2 MUST explicitly be "definition of a child under section 2".
- Query 1: The original query cleaned up.
- Query 2: Exact legal terminology (e.g., "child").
- Query 3: Broad semantic intent.

Output ONLY a valid JSON object matching this exact format:
{{
    "act": "BNS", 
    "expanded_query": "Query 1. Query 2. Query 3."
}}
Do not output any markdown formatting like ```json."""

    try:
        response = await client.chat.completions.create(
            model=model_id,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=150
        )
        content = response.choices[0].message.content
        import json
        clean = content.replace("```json", "").replace("```", "").strip()
        if "{" in clean and "}" in clean:
            clean = clean[clean.find("{"):clean.rfind("}")+1]
        return json.loads(clean)
    except Exception as e:
        print(f"DEBUG: Router Failed - {e}")
        return {"act": "ALL", "expanded_query": query}

class StartupError(RuntimeError):
    """The app cannot start. The message says what to do."""


def check_model_folder(name):
    """A model trained here is a folder, which a fresh clone does not have."""
    if name.startswith("training/") and not (BACKEND_DIR.parent / name).is_dir():
        raise StartupError(
            f"The search model folder '{name}' does not exist. Train it (see "
            "training/README.md) or remove the model lines from .env."
        )


def same_model(first, second):
    return first.replace("\\", "/") == second.replace("\\", "/")


def open_collection(client):
    build = "Build it with: python backend/scripts/ingest.py"
    if COLLECTION_NAME not in [c.name for c in client.list_collections()]:
        raise StartupError(
            f"The search index '{COLLECTION_NAME}' does not exist. {build}"
        )
    collection = client.get_collection(COLLECTION_NAME)
    if collection.count() == 0:
        raise StartupError(f"The search index '{COLLECTION_NAME}' is empty. {build}")
    # Indexes built by older versions do not record their model
    built_with = (collection.metadata or {}).get("embedding_model")
    if built_with and not same_model(built_with, EMBEDDING_NAME):
        raise StartupError(
            f"The search index '{COLLECTION_NAME}' was built with '{built_with}', "
            f"but .env selects '{EMBEDDING_NAME}'. {build}"
        )
    return collection


def new_client():
    """A client for the language model (OpenRouter or any OpenAI compatible one)."""
    if USE_OPENROUTER:
        api_key = os.getenv("OPENROUTER_API_KEY")
    else:
        api_key = os.getenv("LLM_API_KEY") or "local"
    return AsyncOpenAI(
        base_url=LLM_BASE_URL,
        api_key=api_key or "missing",
        timeout=LLM_TIMEOUT,
        max_retries=1,
        default_headers={"HTTP-Referer": "http://localhost:8000", "X-Title": "LEGALI"},
    )


class LegalRAG:
    def __init__(self):
        check_model_folder(EMBEDDING_NAME)
        check_model_folder(os.getenv("RERANKER_MODEL") or "")

        print(f"Connecting to Vector DB at {DB_DIR}...")
        self.client = chromadb.PersistentClient(path=str(DB_DIR))
        self.collection = open_collection(self.client)

        print(f"Loading embedding model: {EMBEDDING_MODEL}...")
        self.embedder = SentenceTransformer(EMBEDDING_MODEL, device=SEARCH_DEVICE)

        print("Loading Cross-Encoder Reranker...")
        from langchain_community.cross_encoders import HuggingFaceCrossEncoder

        from backend.app.retrieval import build_search

        self.reranker = HuggingFaceCrossEncoder(
            model_name=RERANKER_MODEL,
            model_kwargs={"device": SEARCH_DEVICE} if SEARCH_DEVICE else {},
        )

        self.sections = staged.load_sections()  # whole sections
        if ANSWER_MODE == "choose":
            print("Preparing the example questions...")
            self.examples = choose.ExampleIndex()

        print("Preparing the search...")
        self.search = build_search(self.embedder, self.collection, self.reranker)
        # The search models are used by one request at a time
        self.search_lock = threading.Lock()

        self.chats = None
        if SAVE_CHATS:
            try:
                self.chats = ChatStore(SQLITE_DB_PATH)
            except Exception as e:
                print(f"WARNING: chat history is off, the database failed: {e}")

        if USE_OPENROUTER and not os.getenv("OPENROUTER_API_KEY"):
            print("WARNING: OPENROUTER_API_KEY not found in .env")
        print(f"Answer mode '{ANSWER_MODE}', model '{ANSWER_MODEL}' at {LLM_BASE_URL}")
        self.async_client = new_client()

    def _log(self, trace_id, message):
        extra = {"trace_id": trace_id}
        logging.LoggerAdapter(logging.getLogger("LEGALI"), extra).info(message)

    async def llm_problem(self):
        """Why the language model cannot be used, or an empty string."""
        # OpenRouter lists its models without a key, so the key is checked first
        if USE_OPENROUTER:
            key = os.getenv("OPENROUTER_API_KEY", "")
            if not key or "your_api_key" in key:
                return "OPENROUTER_API_KEY is not set in .env"
        try:
            quick = self.async_client.with_options(timeout=5, max_retries=0)
            listed = await quick.models.list()
        except OpenAIError:
            return "the language model server does not answer"
        names = {model.id for model in listed.data}
        names |= {name.removesuffix(":latest") for name in names}
        if ANSWER_MODEL not in names:
            return f"the model '{ANSWER_MODEL}' is not available"
        return ""

    def retrieve(self, query, top_k=10):
        """The chunks that fit the question best, in Chroma's result layout."""
        with self.search_lock:
            found = self.search.invoke(query)

        chosen, schedule_count = [], 0
        for doc in found:
            section = str(doc.metadata.get("section_number", ""))
            if section.startswith("First Schedule"):
                if schedule_count >= MAX_SCHEDULE_CHUNKS:
                    continue
                schedule_count += 1
            chosen.append(doc)
        chosen = chosen[:top_k]

        scores = [doc.metadata["score"] for doc in found]
        return {
            "best_score": max(scores, default=float("-inf")),
            "ids": [[doc.metadata.get("id", "unknown") for doc in chosen]],
            "documents": [[doc.page_content for doc in chosen]],
            "metadatas": [[doc.metadata for doc in chosen]],
            "distances": [[0.0 for _ in chosen]],
        }

    async def pipeline(self, query, client, top_k):
        """
        Yields the answer as events: {"chunk": text} pieces, then
        {"citations": [...], "chips": [...]}.
        """
        if ANSWER_MODE == "choose":
            events = self.chosen_events(query, client)
        else:
            events = self.generated_events(query, client, top_k)
        async for event in events:
            yield event

    async def chosen_events(self, query, client):
        """The search-and-choose pipeline (choose.py)."""
        selection = await choose.find_sections(
            client, CHOOSE_MODEL, query,
            self.retrieve, self.examples, self.sections, MIN_RELEVANCE,
        )  # fmt: skip
        async for piece in choose.stream_answer(
            client,
            CHOOSE_MODEL,
            query,
            selection,
            self.sections,
            summaries=SUMMARY_MODE == "unverified",
        ):
            yield {"chunk": piece}
        yield {
            "citations": choose.citations(selection, self.sections),
            "chips": [],
            "status": selection.status,
        }

    async def generated_events(self, query, client, top_k):
        """The "direct" and "staged" modes: a model writes the whole answer."""
        is_staged = ANSWER_MODE == "staged"
        if is_staged:
            retrieval = await staged.find_sections(
                client, STAGED_MODEL, query, self.retrieve, self.sections
            )
        else:
            # 0. Agentic Query Expansion (Lexical Gap Bridging)
            search_query = query
            if QUERY_EXPANSION:
                filters = await analyze_query_for_filters(query, client, LLM_MODEL)
                search_query = filters.get("expanded_query", query)

            # 1. Retrieve using Expanded Keywords
            retrieval = await asyncio.to_thread(self.retrieve, search_query, top_k)
        ids = retrieval['ids'][0]
        docs = retrieval['documents'][0]
        metas = retrieval['metadatas'][0]

        # LAYER A: Retrieval Gate
        if not ids:
             yield {"chunk": NO_ANSWER}
             yield {"citations": [], "chips": [], "status": status.NO_MATCH}
             return

        # 2. Build Context & Citations
        formatted_context_parts = []
        final_citations = []
        seen_sections = set()
        
        for i, src_id in enumerate(ids):
            meta = metas[i] if metas[i] is not None else {}
            title = meta.get('title', 'Unknown Title')
            text = docs[i]
            
            act = expand_act_name(meta.get('act', 'Unknown Act'))
            
            # Safely extract and sanitize the section
            raw_section = str(meta.get('number', meta.get('section_number', '')))
            if not raw_section or raw_section == "?" or "unknown" in raw_section.lower():
                display_section = "Schedule / Annexure"
            else:
                display_section = raw_section

            # Safely extract and sanitize the chapter
            raw_chapter = str(meta.get('chapter', ''))
            if not raw_chapter or "unknown" in raw_chapter.lower():
                display_chapter = "General Provisions"
            else:
                display_chapter = raw_chapter.replace("CHAPTER", "").strip()
            
            chunk_str = build_context_block(act, display_section, title, src_id, text)
            formatted_context_parts.append(chunk_str)
            
            cit_key = f"{act}::{display_section}"
            
            if cit_key not in seen_sections:
                seen_sections.add(cit_key)
                final_citations.append({
                    "act": act,
                    "section": display_section,
                    "chapter": display_chapter,
                    "text": text[:250] + "...",
                    "id": src_id
                })
            
        context_str = "\n".join(formatted_context_parts)
        
        # 3. System Prompt
        if is_staged:
            system_prompt = staged.ANSWER_PROMPT
            user_prompt = (
                f"SECTIONS:\n{context_str}\nQUESTION:\n{query}\n\n"
                f"LEGAL ISSUES (use these terms): {'; '.join(retrieval['issues'])}"
            )
            model_id = STAGED_MODEL
        else:
            system_prompt = choose_system_prompt(query)
            user_prompt = build_user_prompt(context_str, query)
            model_id = LLM_MODEL
        # Earlier turns are left out on purpose. With them, the small model copied
        # its earlier answers and cited sections that were not retrieved.
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        # 4. Stream Generation
        yield {"chunk": GENERATED_WARNING}
        full_response_text = ""
        stream = await client.chat.completions.create(
            model=model_id,
            messages=messages,
            temperature=0.0,
            max_tokens=900 if is_staged else 2000,
            stream=True,
        )
        async for chunk in stream:
            if hasattr(chunk, "choices") and len(chunk.choices) > 0:
                content = chunk.choices[0].delta.content or ""
                if content:
                    full_response_text += content
                    yield {"chunk": content}

        # Added by code, so that it can never be left out
        if is_staged:
            full_response_text += staged.NOTICE
            yield {"chunk": staged.NOTICE}

        # 5. Post-Processing
        answer_parts = full_response_text.split("SUGGESTED_Q:")
        answer_text = answer_parts[0].strip()

        suggested_questions = []
        if len(answer_parts) > 1:
            for part in answer_parts[1:]:
                q = part.strip().split("\\n")[0].strip()
                if q: suggested_questions.append(q)
        suggested_questions = suggested_questions[:5]

        result = status.ANSWERED
        if "does not contain information" in answer_text:
             final_citations = []
             result = status.NO_MATCH

        yield {
            "citations": final_citations,
            "chips": suggested_questions,
            "status": result,
        }

    async def answer_events(
        self, query, history=None, top_k=TOP_K, session_id=None, client=None
    ):
        """
        The one way every question is answered (web page, API and Streamlit).
        Yields the pipeline's events and ends with {"done": true}, or with
        {"error": ...} if the answer could not be finished. A "status" value
        (status.py) comes with the citations, or just before the error.
        """
        trace_id = str(uuid.uuid4())
        start = time.time()
        client = client or self.async_client
        asked = f": {query}" if LOG_QUESTIONS else f" ({len(query)} characters)"
        self._log(trace_id, f"Question{asked}, mode {ANSWER_MODE}")

        if session_id and self.chats:
            try:
                history = await asyncio.to_thread(self.chats.messages, session_id)
            except Exception as e:
                self._log(trace_id, f"Reading chat history failed: {type(e).__name__}")
        question, earlier = followups.resolve(query, history or [])

        text, result, error = "", "", ""
        try:
            if earlier:
                note = f"(Read as a follow-up to your question: “{earlier}”)\n\n"
                text += note
                yield {"chunk": note}
            async for event in self.pipeline(question, client, top_k):
                text += event.get("chunk", "")
                if "citations" in event:
                    sections = [c["id"] for c in event["citations"]]
                    self._log(trace_id, f"Sections: {sections}")
                result = event.get("status", result)
                yield event
        except UnreadableReply as e:
            self._log(trace_id, f"Unreadable model reply: {e}")
            result, error = status.SYSTEM_ERROR, UNREADABLE_ERROR
        except UNAVAILABLE as e:
            self._log(trace_id, f"Language model unavailable: {type(e).__name__}")
            result, error = status.MODEL_UNAVAILABLE, LLM_ERROR
        except OpenAIError as e:
            self._log(trace_id, f"Language model failed: {type(e).__name__}")
            result, error = status.SYSTEM_ERROR, MODEL_ERROR
        except Exception:
            logger.exception("Answering failed", extra={"trace_id": trace_id})
            result, error = status.SYSTEM_ERROR, SEARCH_ERROR

        if error:
            self._log(trace_id, f"Status: {result}")
            yield {"status": result}
            yield {"error": error}
            return

        # Only finished answers are saved
        if session_id and self.chats:
            try:
                await asyncio.to_thread(
                    self.chats.save_exchange, session_id, query, text
                )
            except Exception as e:
                self._log(trace_id, f"Saving chat history failed: {type(e).__name__}")
        self._log(
            trace_id, f"Status: {result}, answered in {time.time() - start:.1f} s"
        )
        yield {"done": True}

    async def stream_search(self, query, history=None, top_k=TOP_K, session_id=None):
        """
        Generator that yields Server-Sent Events (SSE) data.
        """
        async for event in self.answer_events(query, history, top_k, session_id):
            yield f"data: {json.dumps(event)}\n\n"
            await asyncio.sleep(0)

    async def aquery(self, question, history=None, session_id=None, client=None):
        """The same answer as stream_search, collected into one dictionary."""
        text, citations, suggestions, result = "", [], [], ""
        details = {"question": question, "mode": ANSWER_MODE, "model": ANSWER_MODEL}
        events = self.answer_events(
            question, history, session_id=session_id, client=client
        )
        async for event in events:
            result = event.get("status", result)
            if "error" in event:
                return {
                    "error": event["error"],
                    "status": result,
                    "debug_metadata": {**details, "status": "FAILED"},
                }
            text += event.get("chunk", "")
            citations = event.get("citations", citations)
            suggestions = event.get("chips", suggestions)
        return {
            "answer": text.split("SUGGESTED_Q:")[0].strip(),
            "status": result,
            "citations": citations,
            "suggested_questions": suggestions,
            "debug_metadata": {**details, "status": "SUCCESS"},
        }

    def query(self, user_question, history=None):
        """For scripts and Streamlit, which do not run an event loop."""

        async def run():
            # A client belongs to the event loop it was made in
            async with new_client() as client:
                return await self.aquery(user_question, history, client=client)

        return asyncio.run(run())


if __name__ == "__main__":
    rag = LegalRAG()
    result = rag.query("What is the punishment for murder?")
    print(json.dumps(result, indent=2))
