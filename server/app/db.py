"""SQLite WAL persistence for per-agent mailboxes and messages."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple


class InboxStore:
    """Thread-safe SQLite store for agents and incoming emails."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agents (
                    mailbox TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    revoked_at REAL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    mailbox TEXT NOT NULL,
                    delivered_to TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    text_body TEXT NOT NULL,
                    html_body TEXT NOT NULL,
                    otps_json TEXT NOT NULL,
                    links_json TEXT NOT NULL,
                    received_at REAL NOT NULL,
                    consumed_at REAL,
                    external_id TEXT,
                    spf_result TEXT NOT NULL DEFAULT 'unavailable',
                    dkim_result TEXT NOT NULL DEFAULT 'unavailable',
                    spf_results_json TEXT NOT NULL DEFAULT '[]',
                    dkim_results_json TEXT NOT NULL DEFAULT '[]'
                )
                """
            )
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(messages)").fetchall()}
            if "consumed_at" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN consumed_at REAL")
            if "external_id" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN external_id TEXT")
            if "spf_result" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN spf_result TEXT NOT NULL DEFAULT 'unavailable'")
            if "dkim_result" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN dkim_result TEXT NOT NULL DEFAULT 'unavailable'")
            if "spf_results_json" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN spf_results_json TEXT NOT NULL DEFAULT '[]'")
            if "dkim_results_json" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN dkim_results_json TEXT NOT NULL DEFAULT '[]'")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_mailbox_time ON messages (mailbox, received_at DESC, id DESC)"
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_mailbox_external_id "
                "ON messages (mailbox, external_id) WHERE external_id IS NOT NULL"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ingest_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recipient TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ingest_events_time ON ingest_events (created_at DESC, id DESC)")

    def upsert_agent(self, mailbox: str, display_name: str, token_hash: str) -> Dict[str, Any]:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agents (mailbox, display_name, token_hash, active, created_at, revoked_at)
                VALUES (?, ?, ?, 1, ?, NULL)
                ON CONFLICT(mailbox) DO UPDATE SET
                    display_name = excluded.display_name,
                    token_hash = excluded.token_hash,
                    active = 1,
                    revoked_at = NULL
                """,
                (mailbox, display_name, token_hash, now),
            )
        return {"mailbox": mailbox, "display_name": display_name, "active": True, "created_at": now}

    def revoke_agent(self, mailbox: str) -> bool:
        now = time.time()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE agents SET active = 0, revoked_at = ? WHERE mailbox = ? AND active = 1",
                (now, mailbox),
            )
            return cur.rowcount == 1

    def get_agent_by_token_hash(self, token_hash: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT mailbox, display_name, active, created_at FROM agents WHERE token_hash = ? AND active = 1",
                (token_hash,),
            ).fetchone()
            return dict(row) if row else None

    def list_agents(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT a.mailbox, a.display_name, a.active, a.created_at, a.revoked_at,
                       COUNT(m.id) AS message_count,
                       SUM(CASE WHEN m.id IS NOT NULL AND m.consumed_at IS NULL THEN 1 ELSE 0 END) AS unread_count
                FROM agents a
                LEFT JOIN messages m ON m.mailbox = a.mailbox
                GROUP BY a.mailbox
                ORDER BY a.mailbox ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def insert_message(
        self,
        mailbox: str,
        delivered_to: str,
        sender: str,
        subject: str,
        text_body: str,
        html_body: str,
        otps: List[str],
        links: List[str],
        external_id: Optional[str] = None,
        spf_result: str = "unavailable",
        dkim_result: str = "unavailable",
        spf_results: Optional[List[Dict[str, Any]]] = None,
        dkim_results: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[int, bool]:
        """Insert a message, returning ``(message_id, created)`` (idempotent on ``(mailbox, external_id)``)."""
        now = time.time()
        with self._connect() as conn:
            if external_id:
                existing = conn.execute(
                    "SELECT id FROM messages WHERE mailbox = ? AND external_id = ?",
                    (mailbox, external_id),
                ).fetchone()
                if existing:
                    return int(existing["id"]), False
            try:
                cur = conn.execute(
                    """
                    INSERT INTO messages (
                        mailbox, delivered_to, sender, subject, text_body, html_body, otps_json, links_json, received_at, external_id,
                        spf_result, dkim_result, spf_results_json, dkim_results_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mailbox,
                        delivered_to,
                        sender,
                        subject,
                        text_body,
                        html_body,
                        json.dumps(otps),
                        json.dumps(links),
                        now,
                        external_id,
                        spf_result,
                        dkim_result,
                        json.dumps(spf_results or []),
                        json.dumps(dkim_results or []),
                    ),
                )
                return int(cur.lastrowid), True
            except sqlite3.IntegrityError:
                if external_id:
                    existing = conn.execute(
                        "SELECT id FROM messages WHERE mailbox = ? AND external_id = ?",
                        (mailbox, external_id),
                    ).fetchone()
                    if existing:
                        return int(existing["id"]), False
                raise

    @staticmethod
    def _row_to_message(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "mailbox": row["mailbox"],
            "delivered_to": row["delivered_to"],
            "sender": row["sender"],
            "subject": row["subject"],
            "text_body": row["text_body"],
            "html_body": row["html_body"],
            "otps": json.loads(row["otps_json"]),
            "links": json.loads(row["links_json"]),
            "received_at": row["received_at"],
            "consumed_at": row["consumed_at"],
            "spf_result": row["spf_result"],
            "dkim_result": row["dkim_result"],
            "spf_results": json.loads(row["spf_results_json"]),
            "dkim_results": json.loads(row["dkim_results_json"]),
        }

    def list_messages(
        self,
        mailbox: Optional[str] = None,
        alias: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 20,
        unread_only: bool = False,
        since: Optional[float] = None,
        sender: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if mailbox:
            clauses.append("mailbox = ?")
            params.append(mailbox)
        if alias:
            clauses.append("delivered_to = ?")
            params.append(alias.strip().lower())
        if sender:
            clauses.append("sender LIKE ?")
            params.append(f"%{sender.strip()}%")
        if unread_only:
            clauses.append("consumed_at IS NULL")
        if since is not None:
            clauses.append("received_at > ?")
            params.append(since)
        if query:
            like = f"%{query.strip()}%"
            clauses.append("(subject LIKE ? OR sender LIKE ? OR text_body LIKE ? OR html_body LIKE ?)")
            params.extend([like, like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM messages {where} ORDER BY received_at DESC, id DESC LIMIT ?"
        params.append(max(1, min(limit, 100)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_message(r) for r in rows]

    def consume_message(self, message_id: int, mailbox: Optional[str] = None) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._connect() as conn:
            if mailbox is not None:
                cur = conn.execute(
                    "UPDATE messages SET consumed_at = COALESCE(consumed_at, ?) WHERE id = ? AND mailbox = ?",
                    (now, message_id, mailbox),
                )
            else:
                cur = conn.execute(
                    "UPDATE messages SET consumed_at = COALESCE(consumed_at, ?) WHERE id = ?",
                    (now, message_id),
                )
            if cur.rowcount == 0:
                return None
        return self.get_message(message_id=message_id, mailbox=mailbox)

    def delete_message(self, message_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))
            return cur.rowcount == 1

    def purge_messages(self, older_than_days: int = 30, mailbox: Optional[str] = None) -> int:
        cutoff = time.time() - max(0, older_than_days) * 86400
        with self._connect() as conn:
            if mailbox:
                cur = conn.execute(
                    "DELETE FROM messages WHERE mailbox = ? AND received_at < ?",
                    (mailbox, cutoff),
                )
            else:
                cur = conn.execute("DELETE FROM messages WHERE received_at < ?", (cutoff,))
            return int(cur.rowcount)

    def record_ingest_event(
        self, recipient: str, sender: str, subject: str, status: str, detail: str
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ingest_events (recipient, sender, subject, status, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (recipient[:256], sender[:256], subject[:256], status, detail[:512], now),
            )
            conn.execute(
                "DELETE FROM ingest_events WHERE id NOT IN (SELECT id FROM ingest_events ORDER BY id DESC LIMIT 200)"
            )

    def list_ingest_events(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, recipient, sender, subject, status, detail, created_at FROM ingest_events ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_message(self, message_id: int, mailbox: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            if mailbox is not None:
                row = conn.execute(
                    "SELECT * FROM messages WHERE id = ? AND mailbox = ?",
                    (message_id, mailbox),
                ).fetchone()
            else:
                row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            return self._row_to_message(row) if row else None
