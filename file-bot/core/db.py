"""SQLite: пользователи с правом загрузки, файлы, сообщения."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Iterable, Optional

from core.config import DB_PATH


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS uploaders (
                user_id  INTEGER PRIMARY KEY,
                added_by INTEGER,
                added_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id     TEXT NOT NULL,
                message_id  INTEGER NOT NULL,
                chat_id     INTEGER NOT NULL,
                file_name   TEXT NOT NULL,
                file_size   INTEGER NOT NULL,
                caption     TEXT,
                uploaded_by INTEGER NOT NULL,
                uploaded_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_files_uploaded_at ON files(uploaded_at DESC)"
        )


# ---------- права ----------

def add_uploader(user_id: int, added_by: int) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO uploaders(user_id, added_by, added_at) VALUES (?,?,?)",
            (user_id, added_by, int(time.time())),
        )


def remove_uploader(user_id: int) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM uploaders WHERE user_id = ?", (user_id,))
        return cur.rowcount > 0


def list_uploaders() -> list[int]:
    with _connect() as conn:
        rows = conn.execute("SELECT user_id FROM uploaders ORDER BY added_at").fetchall()
    return [int(r["user_id"]) for r in rows]


def is_uploader(user_id: int) -> bool:
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM uploaders WHERE user_id = ?", (user_id,)
        ).fetchone()
    return row is not None


# ---------- файлы ----------

def add_file(*, file_id, message_id, chat_id, file_name, file_size, caption, uploaded_by) -> int:
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO files(file_id, message_id, chat_id, file_name, file_size,
                              caption, uploaded_by, uploaded_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (file_id, message_id, chat_id, file_name, file_size, caption, uploaded_by, int(time.time())),
        )
        return int(cur.lastrowid)


def get_file(pk: int) -> Optional[sqlite3.Row]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id = ?", (pk,)).fetchone()
    return row


def delete_file_row(pk: int) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM files WHERE id = ?", (pk,))
        return cur.rowcount > 0


def count_files() -> int:
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM files").fetchone()
    return int(row["c"])


def page_files(offset: int, limit: int) -> list[sqlite3.Row]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM files ORDER BY uploaded_at DESC, id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return list(rows)


def find_files(query: str, limit: int = 10) -> list[sqlite3.Row]:
    like = f"%{query.strip()}%"
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM files
            WHERE file_name LIKE ? OR IFNULL(caption, '') LIKE ?
            ORDER BY uploaded_at DESC, id DESC
            LIMIT ?
            """,
            (like, like, limit),
        ).fetchall()
    return list(rows)


def all_file_ids() -> Iterable[str]:
    with _connect() as conn:
        for row in conn.execute("SELECT file_id FROM files"):
            yield str(row["file_id"])
