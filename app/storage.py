"""SQLite persistence for conversations and chat messages."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChatStorage:
    """Lightweight SQLite-backed store for conversations, messages, and uploaded files."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.uploads_dir = db_path.parent / "uploads"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL DEFAULT 'default',
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    attachments_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (conversation_id)
                        REFERENCES conversations(id)
                        ON DELETE CASCADE
                );
                """
            )
            conv_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(conversations)").fetchall()
            }
            if "client_id" not in conv_cols:
                conn.execute(
                    "ALTER TABLE conversations ADD COLUMN client_id TEXT NOT NULL DEFAULT 'default'"
                )
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(messages)").fetchall()
            }
            if "attachments_json" not in cols:
                conn.execute(
                    "ALTER TABLE messages ADD COLUMN attachments_json TEXT NOT NULL DEFAULT '[]'"
                )

    def create_conversation(
        self, title: str = "New Chat", client_id: str = "default"
    ) -> dict:
        """Create and return a new empty conversation."""
        conv_id = uuid.uuid4().hex[:12]
        now = _utc_now()
        clean_title = title.strip() or "New Chat"
        clean_client = client_id.strip() or "default"
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, client_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (conv_id, clean_client, clean_title, now, now),
            )
        return {
            "id": conv_id,
            "title": clean_title,
            "created_at": now,
            "updated_at": now,
        }

    def list_conversations(self, client_id: str = "default") -> list[dict]:
        """Return conversations for a client ordered from most recently updated to oldest."""
        clean_client = client_id.strip() or "default"
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, created_at, updated_at FROM conversations WHERE client_id = ? ORDER BY updated_at DESC",
                (clean_client,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_conversation(
        self, conversation_id: str, client_id: str = "default"
    ) -> dict | None:
        """Return a conversation with its ordered messages, or None if not found."""
        clean_client = client_id.strip() or "default"
        with self._connect() as conn:
            conv = conn.execute(
                "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ? AND client_id = ?",
                (conversation_id, clean_client),
            ).fetchone()
            if conv is None:
                return None
            msgs = conn.execute(
                "SELECT id, role, content, attachments_json, created_at FROM messages WHERE conversation_id = ? ORDER BY id ASC",
                (conversation_id,),
            ).fetchall()
        result = dict(conv)
        parsed_msgs: list[dict] = []
        for row in msgs:
            item = dict(row)
            raw_att = item.pop("attachments_json", "[]")
            try:
                item["attachments"] = json.loads(raw_att) if raw_att else []
            except json.JSONDecodeError:
                item["attachments"] = []
            parsed_msgs.append(item)
        result["messages"] = parsed_msgs
        return result

    def delete_conversation(
        self, conversation_id: str, client_id: str = "default"
    ) -> bool:
        """Delete a conversation, its messages, and any uploaded files."""
        clean_client = client_id.strip() or "default"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.attachments_json
                FROM messages m
                JOIN conversations c ON c.id = m.conversation_id
                WHERE m.conversation_id = ? AND c.client_id = ?
                """,
                (conversation_id, clean_client),
            ).fetchall()
            cursor = conn.execute(
                "DELETE FROM conversations WHERE id = ? AND client_id = ?",
                (conversation_id, clean_client),
            )
        if cursor.rowcount > 0:
            for row in rows:
                try:
                    attachments = json.loads(row["attachments_json"] or "[]")
                except json.JSONDecodeError:
                    continue
                for att in attachments:
                    stored_name = att.get("stored_name")
                    if stored_name:
                        file_path = self.uploads_dir / Path(stored_name).name
                        file_path.unlink(missing_ok=True)
        return cursor.rowcount > 0

    def update_title(self, conversation_id: str, title: str) -> None:
        """Update a conversation's title and timestamp."""
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (title.strip() or "New Chat", now, conversation_id),
            )

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        attachments: list[dict] | None = None,
    ) -> dict:
        """Append a message to an existing conversation and bump `updated_at`."""
        now = _utc_now()
        clean_attachments = attachments or []
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO messages (conversation_id, role, content, attachments_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (conversation_id, role, content, json.dumps(clean_attachments), now),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            msg_id = cursor.lastrowid
        return {
            "id": msg_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "attachments": clean_attachments,
            "created_at": now,
        }
