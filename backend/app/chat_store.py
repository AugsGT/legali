"""
Chat history in SQLite. Every call opens its own connection, so requests running
at the same time do not share one.
"""

import sqlite3
from contextlib import closing

TITLE_CHARS = 35


class ChatStore:
    def __init__(self, path):
        self.path = str(path)
        self.run(
            """CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        self.run(
            """CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                role TEXT,
                content TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(session_id) REFERENCES sessions(id)
            )"""
        )

    def connect(self):
        return closing(sqlite3.connect(self.path, timeout=5))

    def run(self, statement, values=()):
        with self.connect() as conn, conn:
            conn.execute(statement, values)

    def save_exchange(self, session_id, question, answer):
        """Saves a question and its finished answer together, or neither."""
        title = question
        if len(title) > TITLE_CHARS:
            title = title[:TITLE_CHARS] + "..."
        with self.connect() as conn, conn:
            conn.execute(
                "INSERT OR IGNORE INTO sessions (id, title) VALUES (?, ?)",
                (session_id, title),
            )
            conn.executemany(
                "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
                [
                    (session_id, "user", question),
                    (session_id, "assistant", answer),
                ],
            )

    def messages(self, session_id):
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id",
                (session_id,),
            ).fetchall()
        return [{"role": role, "content": content} for role, content in rows]

    def delete(self, session_id):
        with self.connect() as conn, conn:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
