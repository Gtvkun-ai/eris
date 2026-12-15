# -*- coding: utf-8 -*-
"""Clean 2-tier Hybrid Memory for Eris: living user_profile.md + SQLite FTS5 episodic store."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path


class ErisMemory:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.profile_path = self.base_dir / "user_profile.md"
        self.db_path = self.base_dir / "memory.db"
        self._init_db()
        if not self.profile_path.is_file():
            self.profile_path.write_text(
                "# Hồ sơ người dùng (Eris Living Profile)\n"
                "- Chủ nhân đang phát triển dự án Eris AI.\n"
                "- Thích phong cách trò chuyện tự nhiên, sắc sảo, thẳng thắn.\n",
                encoding="utf-8",
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL DEFAULT 'fact',
                    content TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
                USING fts5(content, tags, content='memories', content_rowid='id')
                """
            )
            conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts(rowid, content, tags)
                    VALUES (new.id, new.content, new.tags);
                END;
                """
            )
            conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content, tags)
                    VALUES ('delete', old.id, old.content, old.tags);
                END;
                """
            )

    def read_profile(self, max_chars: int = 1200) -> str:
        try:
            return self.profile_path.read_text(encoding="utf-8").strip()[:max_chars]
        except Exception:
            return ""

    def update_profile(self, note: str) -> str:
        clean = " ".join(note.strip().split())
        if not clean:
            return "Skipped empty note."
        existing = self.read_profile(max_chars=8000)
        if clean.lower() in existing.lower():
            return "Already present in user_profile.md."
        with self.profile_path.open("a", encoding="utf-8") as fh:
            fh.write(f"- {clean}\n")
        return f"Updated user_profile.md: {clean}"

    def save(self, content: str, *, kind: str = "fact", tags: str = "") -> int:
        clean = content.strip()
        if not clean:
            raise ValueError("Memory content cannot be empty")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO memories(kind, content, tags, created_at) VALUES (?, ?, ?, ?)",
                (kind.strip() or "fact", clean, tags.strip(), time.time()),
            )
            return int(cur.lastrowid or 0)

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, object]]:
        q = query.strip()
        limit = max(1, min(20, int(limit)))
        with self._connect() as conn:
            if not q:
                rows = conn.execute(
                    "SELECT id, kind, content, tags, created_at FROM memories ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                tokens = [t.replace('"', "") for t in q.split() if t.strip()]
                fts_q = " OR ".join(f'"{t}"' for t in tokens[:8])
                try:
                    rows = conn.execute(
                        """
                        SELECT m.id, m.kind, m.content, m.tags, m.created_at
                        FROM memories_fts f
                        JOIN memories m ON m.id = f.rowid
                        WHERE memories_fts MATCH ?
                        ORDER BY bm25(memories_fts), m.id DESC
                        LIMIT ?
                        """,
                        (fts_q, limit),
                    ).fetchall()
                except sqlite3.OperationalError:
                    rows = conn.execute(
                        "SELECT id, kind, content, tags, created_at FROM memories WHERE content LIKE ? ORDER BY id DESC LIMIT ?",
                        (f"%{q}%", limit),
                    ).fetchall()
        return [dict(r) for r in rows]
