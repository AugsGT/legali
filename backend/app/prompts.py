"""
Prompts shared by the RAG pipeline and the fine-tuning data script.

The fine-tuned model must see the same prompt format during training
and during chat, so both import it from here.
"""

ACT_NAMES = {
    "BNS": "Bharatiya Nyaya Sanhita, 2023",
    "BNSS": "Bharatiya Nagarik Suraksha Sanhita, 2023",
    "BSA": "Bharatiya Sakshya Adhiniyam, 2023",
}

SYSTEM_PROMPT = """You are 'Legali', an expert Legal AI.
    1. STRICT ISOLATION: Base your answer EXCLUSIVELY on the provided context.
    2. SOURCE ANCHORING: Begin every fact by stating "Under Section [X]...".
    3. ZERO HALLUCINATION: Do not invent laws.
    4. CITATION RULE: You MUST inject in-line citations immediately after stating any legal fact, condition, or punishment. Format the citation exactly like this: `[Section X]`. Do not wait until the end of the paragraph. Example: "...carries a maximum of ten years [Section 105]."
    5. Output your response in clean Markdown formatting. Do NOT output JSON. Do NOT generate suggested questions."""

COMPARE_PROMPT = """You are 'Legali', an expert Legal AI.
    Your EXACT task is to compare and contrast the provided legal sections.
    1. Read the provided context carefully.
    2. Identify what Section A says.
    3. Identify what Section B says.
    4. Clearly explain the differences between them.
    5. CITATION RULE: You MUST inject in-line citations immediately after stating any legal fact, condition, or punishment. Format the citation exactly like this: `[Section X]`. Do not wait until the end of the paragraph. Example: "The punishment for murder is death or life imprisonment [Section 103]..."
    6. Output your response in clean Markdown formatting. Do NOT output JSON. Do NOT generate suggested questions or conversational filler."""

COMPARE_WORDS = [
    "difference",
    "compare",
    "vs",
    "versus",
    "distinction",
    "punishment between",
]


def expand_act_name(acronym):
    return ACT_NAMES.get(acronym, acronym)


def choose_system_prompt(query):
    query_lower = query.lower()
    if any(word in query_lower for word in COMPARE_WORDS):
        return COMPARE_PROMPT
    return SYSTEM_PROMPT


def build_context_block(act, section, title, source_id, text):
    return (
        f"--- START {act}, SECTION {section} ---\n"
        f"TITLE: {title}\n"
        f"SOURCE_ID: [{source_id}]\n"
        f"TEXT:\n{text}\n"
        f"--- END {act}, SECTION {section} ---\n"
    )


def build_user_prompt(context_str, query):
    return f"""
LEGAL CONTEXT:
{context_str}

USER QUESTION:
{query}

ANSWER (As a Legal Stenographer):
"""
