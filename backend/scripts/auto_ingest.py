"""
Adds other PDFs to the search index. Put them in backend/data/raw_pdfs, then run
from the project root:
    python backend/scripts/auto_ingest.py

Each new PDF is split into chunks, then the whole index is rebuilt (ingest.py),
so a failure leaves the old index in place.

Limits: the splitting expects headings like "Section 5". The "choose" answer mode
only answers from BNS, BNSS and BSA, so added laws are only used by the "direct"
mode. Their text is not checked by anyone.
"""

import re
import sys
from pathlib import Path

import pdfplumber

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.append(str(ROOT_DIR))

from backend.app.create_chunks import chunk_section
from backend.app.files import write_json
from backend.scripts.ingest import ingest

RAW_PDF_DIR = ROOT_DIR / "backend" / "data" / "raw_pdfs"
FINAL_DATA_DIR = ROOT_DIR / "backend" / "data" / "final"
SECTION_START = r"(?=\b(?:Section|Sec\.)\s+\d+\b)"


def extract_text_from_pdf(path):
    print(f"Extracting text from: {path.name}...")
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def split_into_chunks(act, text):
    chunks = []
    for part in re.split(SECTION_START, text, flags=re.IGNORECASE):
        if not part.strip():
            continue
        match = re.search(r"\b(?:Section|Sec\.)\s+(\d+[A-Z]?)\b", part, re.IGNORECASE)
        number = match.group(1) if match else "Unknown"
        for chunk_text in chunk_section(f"Section {number}", part.strip()):
            chunks.append(
                {
                    "id": f"{act.upper()}-CHUNK-{len(chunks) + 1}",
                    "act": act,
                    "number": number,
                    "title": f"Section {number}",
                    "chapter": "Unknown",
                    "chunk_index": len(chunks),
                    "text": chunk_text,
                }
            )
    return chunks


def main():
    RAW_PDF_DIR.mkdir(parents=True, exist_ok=True)
    added = 0
    for pdf_path in sorted(RAW_PDF_DIR.glob("*.pdf")):
        output = FINAL_DATA_DIR / f"{pdf_path.stem}_ready_v2.json"
        if output.exists():
            print(f"Skipping {pdf_path.name}: {output.name} already exists.")
            continue
        text = extract_text_from_pdf(pdf_path)
        if not text.strip():
            print(f"Warning: no text in {pdf_path.name} (a scanned PDF?)")
            continue
        # "NDPS Act_1985.pdf" -> "NDPS Act 1985"
        chunks = split_into_chunks(pdf_path.stem.replace("_", " ").title(), text)
        write_json(output, chunks)
        print(f"Saved {len(chunks)} chunks to {output.name}")
        added += 1

    if added:
        ingest()
    else:
        print("Nothing new to add.")


if __name__ == "__main__":
    main()
