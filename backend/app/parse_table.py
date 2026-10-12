"""
Reads the two tables inside BNSS section 359 (offences that may be compounded).

Reading them line by line mixes the three columns into one another, so each line
is cut into its columns and each row is put back together.

parse_gazette.py calls this.
"""

import re

# Where the second and third columns start, for the headings and for the rows.
# The headings are centred, so they start further left than the rows.
HEADING_EDGES = (220, 350)
ROW_EDGES = (250, 350)
# A new sub-section starts here, which ends the table
SUBSECTION_LEFT = (138, 148)


def is_table_start(line):
    return line["text"].strip() in ("TABLE", "Table") and line["x0"] > 250


def is_table_end(line):
    starts_here = SUBSECTION_LEFT[0] <= line["x0"] <= SUBSECTION_LEFT[1]
    return starts_here and bool(re.match(r"\(\d+\)", line["text"]))


def is_column_numbers(line):
    return line["text"].replace(" ", "") == "123"


def columns(line, edges):
    """
    The text of one printed line in each of the three columns. A word belongs to
    the column its first letter starts in.
    """
    chars = [char for char in line["chars"] if char["text"].strip()]
    parts = [[], [], []]
    position = 0
    for word in line["text"].split():
        start = chars[position]["x0"]
        parts[sum(start >= edge for edge in edges)].append(word)
        position += len(word)
    return [" ".join(part) for part in parts]


class Table:
    """Collects the lines of one table."""

    def __init__(self, title):
        self.title = title
        self.heading = [[], [], []]
        self.rows = []  # each row has one list of lines for each column
        self.in_heading = True

    def add(self, line):
        """Takes one printed line. Returns False if it holds no law."""
        if is_column_numbers(line):
            # Printed under the headings, and again at the top of each new page
            self.in_heading = False
            return False

        if self.in_heading:
            for cell, text in zip(self.heading, columns(line, HEADING_EDGES)):
                if text:
                    cell.append(text)
            return True

        cells = columns(line, ROW_EDGES)
        # A section number starts a new row, unless it continues a list of them
        previous = " ".join(self.rows[-1][1]) if self.rows else ""
        if cells[1] and not previous.endswith(","):
            self.rows.append([[], [], []])
        for cell, text in zip(self.rows[-1], cells):
            if text:
                cell.append(text)
        return True

    def lines(self, join_lines):
        """The table as text: one line for the headings and one for each row."""
        rows = [self.heading] + self.rows
        return [self.title] + [
            " | ".join(join_lines(cell) for cell in row) for row in rows
        ]
