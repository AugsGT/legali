"""
Reads the First Schedule of the BNSS: for every offence in the BNS it lists
the punishment, whether it is cognizable and bailable, and the trial court.

parse_gazette.py calls this and adds the result to the corpus.
"""

import re

import pdfplumber

COLUMNS = ["section", "offence", "punishment", "cognizable", "bailable", "court"]

# Left edge of the offence and punishment columns (the same on every page)
OFFENCE_LEFT = 90
PUNISHMENT_LEFT = 188
# The last three columns move a little between pages, so each has a search
# range and the words that normally start it
MOVING_COLUMNS = {
    "cognizable": (272, 312, r"Cognizable|Non-|According"),
    "bailable": (355, 397, r"Bailable|Non-|According"),
    "court": (436, 478, r"Court|Any|Magistrate"),
}
ROW_GAP = 13


def column_edges(words, edges):
    for name, (low, high, pattern) in MOVING_COLUMNS.items():
        found = [
            w["x0"]
            for w in words
            if low <= w["x0"] <= high and re.match(pattern, w["text"])
        ]
        if found:
            edges[name] = min(found) - 3
    return edges


def column_of(x, edges):
    if x < OFFENCE_LEFT:
        return "section"
    if x < PUNISHMENT_LEFT:
        return "offence"
    if x < edges["cognizable"]:
        return "punishment"
    if x < edges["bailable"]:
        return "cognizable"
    if x < edges["court"]:
        return "bailable"
    return "court"


def group_into_lines(words):
    lines = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if not lines or word["top"] - lines[-1][0]["top"] > 3:
            lines.append([])
        lines[-1].append(word)
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def starts_new_value(line, row, edges):
    """True if the line begins a second "Cognizable" entry for the same row."""
    if row is None or not row["cognizable"].endswith("."):
        return False
    return any(
        column_of(w["x0"], edges) == "cognizable"
        and re.match(r"Cognizable|Non-cognizable|According", w["text"])
        for w in line
    )


def parse_rows(pdf_path):
    rows = []
    row = None
    started = False
    edges = {"cognizable": 282, "bailable": 366, "court": 445}

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            lines = page.extract_text_lines(x_tolerance=1.5, return_chars=False)
            if not started:
                if not any("THEFIRSTSCHEDULE" in l["text"].replace(" ", "") for l in lines):
                    continue
                started = True

            # The table starts below the "1 2 3 4 5 6" column numbers
            table_top = None
            table_bottom = page.height
            for line in lines:
                compact = line["text"].replace(" ", "")
                if compact == "123456" and table_top is None:
                    table_top = line["bottom"]
                if "CLASSIFICATIONOFOFFENCESAGAINSTOTHERLAWS" in compact:
                    table_bottom = line["top"] - 1
            if table_top is None:
                continue

            words = [
                w
                for w in page.extract_words(x_tolerance=1.5)
                if table_top < w["top"] < table_bottom
            ]
            edges = column_edges(words, edges)

            last_top = None
            for line in group_into_lines(words):
                top = line[0]["top"]
                gap = 0 if last_top is None else top - last_top
                first = line[0]
                number = column_of(first["x0"], edges) == "section" and re.match(
                    r"\d{2,3}", first["text"]
                )

                new_row = gap > ROW_GAP or starts_new_value(line, row, edges)
                if number or (new_row and row is not None):
                    previous = "" if number else row["number"]
                    row = {name: "" for name in COLUMNS}
                    row["number"] = number.group() if number else previous
                    rows.append(row)

                if row is not None:
                    for word in line:
                        column = column_of(word["x0"], edges)
                        row[column] = (row[column] + " " + word["text"]).strip()
                last_top = top

            if table_bottom < page.height:
                break

    rows = [r for r in rows if r["offence"] and r["punishment"]]
    for previous, current in zip(rows, rows[1:]):
        if not current["section"] and current["number"] == previous["number"]:
            current["section"] = previous["section"]
    return rows


def row_to_text(row):
    return (
        f"Offence under section {row['section'] or row['number']} of the Bharatiya "
        f"Nyaya Sanhita: {row['offence']} Punishment: {row['punishment']} "
        f"Cognizable or non-cognizable: {row['cognizable']} "
        f"Bailable or non-bailable: {row['bailable']} "
        f"Triable by: {row['court']}"
    )


def parse_schedule(pdf_path):
    """One corpus entry for each BNS section listed in the schedule."""
    grouped = {}
    for row in parse_rows(pdf_path):
        grouped.setdefault(row["number"], []).append(row)

    entries = []
    for number, rows in grouped.items():
        entries.append(
            {
                "act": "BNSS",
                "chapter": "THE FIRST SCHEDULE: CLASSIFICATION OF OFFENCES",
                "number": f"First Schedule (BNS {number})",
                "title": (
                    f"{rows[0]['offence'].rstrip('.')}: bailable or not "
                    f"(BNS section {number})."
                ),
                "text": "\n".join(row_to_text(r) for r in rows),
                "rows": rows,
                "source": "Gazette of India, 25 December 2023",
            }
        )
    return entries
