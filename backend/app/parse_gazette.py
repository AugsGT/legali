"""
Parses the official Gazette of India PDFs of BNS, BNSS and BSA.

Page layout: the law is printed in a middle column in 10 point text. Section
titles are printed in the side margins in 8 point text.

Headings between sections are left out of the sections. Every line of the middle
column that is left out is written to legali_skipped_lines.json, so that a person
can check that no law was lost. training/check_corpus.py compares the result with
the PDFs.

Run from the project root (see backend/data/README.md for the PDFs):
    python backend/app/parse_gazette.py
"""

import re
import sys
from pathlib import Path

import pdfplumber

sys.path.append(str(Path(__file__).resolve().parent.parent.parent))

from backend.app.files import write_json
from backend.app.parse_schedule import parse_schedule
from backend.app.parse_table import Table, is_table_end, is_table_start

PDF_DIR = Path("backend/data/official")
OUTPUT_FILE = Path("backend/data/final/legali_corpus.json")
SKIPPED_FILE = Path("backend/data/final/legali_skipped_lines.json")

# File name, number of sections in the enacted law
ACTS = {"BNS": ("bns.pdf", 358), "BNSS": ("bnss.pdf", 531), "BSA": ("bsa.pdf", 170)}

BODY_LEFT = 117
BODY_RIGHT = 481
HEADER_BOTTOM = 76
PAGE_MIDDLE = 298
# A line of law in italics starts at the left edge. An italic heading is indented.
HEADING_INDENT = 140
HEADING_ITALIC_SHARE = 0.8


def text_lines(page, keep, return_chars=False):
    """Lines of the page, using only the characters that pass the filter."""
    filtered = page.filter(lambda obj: obj["object_type"] != "char" or keep(obj))
    return filtered.extract_text_lines(x_tolerance=1.5, return_chars=return_chars)


def in_body_column(char):
    # The last letter of a full line can stick out a little past the column, so a
    # character counts if it starts inside it
    starts_inside = BODY_LEFT - 1 <= char["x0"] < BODY_RIGHT
    return char["top"] > HEADER_BOTTOM and starts_inside


def is_body_char(char):
    return in_body_column(char) and char["size"] >= 9


def is_small_body_char(char):
    # Small capitals in chapter headings are printed in 7 point
    return in_body_column(char) and char["size"] >= 6.5


def is_margin_char(char):
    outside = char["x1"] <= BODY_LEFT + 1 or char["x0"] >= BODY_RIGHT
    return char["top"] > HEADER_BOTTOM and outside and 6.5 <= char["size"] < 9


def is_centered(line):
    middle = (line["x0"] + line["x1"]) / 2
    return line["x0"] > 175 and abs(middle - PAGE_MIDDLE) < 7


def join_lines(lines):
    text = ""
    for line in lines:
        if text.endswith("-") and not text.endswith(("—", "––", " -")):
            text += line  # word like "sub-section" broken over two lines
        else:
            text += " " + line
    return re.sub(r"\s+", " ", text).strip()


def is_italic(line):
    chars = [char for char in line["chars"] if char["text"].strip()]
    italic = sum("Italic" in char["fontname"] for char in chars)
    return bool(chars) and italic >= HEADING_ITALIC_SHARE * len(chars)


def is_sub_heading(line):
    """
    An italic heading between sections, such as "Of theft". Being near the middle
    of the page is not enough: short clauses are printed there too.
    """
    if re.match(r"(Illustration|Explanation)", line["text"].strip()):
        return False
    return line["x0"] > HEADING_INDENT and is_italic(line)


def margin_title(margin, start_top, next_top):
    """Collects the margin note printed beside the first line of a section."""
    notes = []
    for line in margin:
        text = re.sub(r"\b\d{1,3} of \d{4}\.?", "", line["text"]).strip()
        if text:
            notes.append(dict(line, text=text))

    lines = []
    last_top = None
    for line in notes:
        if line["top"] < start_top - 4 or line["top"] >= next_top - 4:
            continue
        if last_top is None and line["top"] > start_top + 6:
            break
        if last_top is not None and line["top"] - last_top > 13:
            break
        lines.append(line["text"])
        last_top = line["top"]
        if line["text"].endswith("."):
            break
    return join_lines(lines)


def is_capitals(text):
    return not re.search(r"[a-z]", text)


def chapter_heading(small_lines, top):
    """The capital letter lines printed under "CHAPTER ..."."""
    words = []
    for line in small_lines:
        if line["top"] <= top + 6 or line["top"] > top + 50:
            continue
        if not is_capitals(line["text"]):
            break
        words.append(line["text"])
    return join_lines(words)


def whole_line(line, small_lines):
    """The line with its small capitals, which the 9 point filter leaves out."""
    for small in small_lines:
        if abs(small["bottom"] - line["bottom"]) < 3:
            return small["text"].strip()
    return line["text"].strip()


def section_text(lines):
    """The lines of a section as one text. A table keeps one line for each row."""
    blocks, running = [], []
    for line in lines:
        if isinstance(line, Table):
            blocks.append(join_lines(running))
            blocks.append("\n".join(line.lines(join_lines)))
            running = []
        else:
            running.append(line)
    blocks.append(join_lines(running))
    return "\n".join(block for block in blocks if block)


def parse_act(act, pdf_path, total, skipped):
    """
    The sections of one Act. The list skipped receives the lines of the middle
    column that are not put into a section.
    """
    sections = []
    current = None
    chapter = ""
    reading_chapter_title = False
    expected = 1
    table = None

    def skip(page_number, text, reason):
        skipped.append(
            {"act": act, "page": page_number, "reason": reason, "text": text}
        )

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            margin = text_lines(page, is_margin_char)
            small = text_lines(page, is_small_body_char)
            starts = []  # (section, top) for sections starting on this page
            finished = False

            for line in text_lines(page, is_body_char, return_chars=True):
                text = line["text"].strip()

                if expected > total and re.search(r"THE (FIRST )?SCHEDULE", text):
                    finished = True
                    break
                if expected > total and re.match(r"[—_]{4,}|S\.K\.G\.|DIWAKAR", text):
                    finished = True
                    break

                # Chapter headings are not always exactly centered
                if line["x0"] > 200 and re.match(r"CHAPTER [IVXL]+$", text):
                    heading = chapter_heading(small, line["top"])
                    chapter = f"{text} {heading}".strip()
                    reading_chapter_title = True
                    skip(page.page_number, text, "chapter")
                    continue
                # The heading was already read, so do not add it to a section
                if reading_chapter_title and is_capitals(text):
                    skip(page.page_number, text, "chapter title")
                    continue
                reading_chapter_title = False

                if table is not None:
                    if not is_table_end(line):
                        if not table.add(line):
                            skip(page.page_number, text, "table column numbers")
                        continue
                    table = None
                if current is not None and is_table_start(line):
                    table = Table(text)
                    current["lines"].append(table)
                    continue

                # "PART II" headings and the initials of small capital headings
                if line["x0"] > 200 and line["x1"] < 420 and is_capitals(text):
                    if re.search(r"[A-Z]", text):
                        heading = whole_line(line, small)
                        skip(page.page_number, heading, "capital heading")
                        continue

                # Ornaments and the rules between parts have no small letters
                if is_centered(line) and is_capitals(text):
                    skip(page.page_number, text, "centred, no small letters")
                    continue
                if is_sub_heading(line):
                    skip(page.page_number, text, "italic sub-heading")
                    continue

                match = re.match(r"(\d{1,3})\s*\.\s*(.*)", text)
                if match and int(match.group(1)) == expected:
                    current = {
                        "act": act,
                        "chapter": chapter,
                        "number": expected,
                        "title": "",
                        "lines": [match.group(2)],
                        "source": "Gazette of India, 25 December 2023",
                    }
                    sections.append(current)
                    starts.append((current, line["top"]))
                    expected += 1
                elif current is not None:
                    current["lines"].append(text)
                else:
                    skip(page.page_number, text, "before section 1")

            for i, (section, top) in enumerate(starts):
                next_top = starts[i + 1][1] if i + 1 < len(starts) else page.height
                section["title"] = margin_title(margin, top, next_top)

            if finished:
                break

    for section in sections:
        section["text"] = section_text(section.pop("lines"))

    return sections


def main():
    corpus = []
    skipped = []
    for act, (file_name, total) in ACTS.items():
        sections = parse_act(act, PDF_DIR / file_name, total, skipped)
        missing_titles = [s["number"] for s in sections if not s["title"]]
        print(f"{act}: {len(sections)} of {total} sections")
        if len(sections) != total:
            raise SystemExit(f"{act}: parsing stopped early, check the PDF")
        if missing_titles:
            print(f"  No title found for sections: {missing_titles}")
        corpus += sections

    schedule = parse_schedule(PDF_DIR / ACTS["BNSS"][0])
    print(f"BNSS First Schedule: {len(schedule)} offence sections")
    corpus += schedule

    write_json(OUTPUT_FILE, corpus)
    print(f"Saved {len(corpus)} entries to {OUTPUT_FILE}")
    write_json(SKIPPED_FILE, skipped)
    print(f"{len(skipped)} lines left out of sections are listed in {SKIPPED_FILE}")


if __name__ == "__main__":
    main()
