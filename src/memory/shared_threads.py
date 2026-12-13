# -*- coding: utf-8 -*-
"""shared_threads.py — Ký ức chuyện chung & inside jokes siêu gọn giữa Eris và người dùng.

Thiết kế:
- Tối đa 8 mục ngắn (<= 140 ký tự/mục), tổng dung lượng đưa vào CharacterPortrait <= ~450 ký tự.
- Không gọi LLM, chỉ stdlib + JSON trong ``.eris_home/memory/core/shared_threads.json``.
- Mỗi mục gắn mốc thời gian tự nhiên qua ``humanize_time_distance`` (vd: "hôm qua", "tuần trước", "cỡ 1 tháng trước").
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

MAX_SHARED_THREADS = 8
MAX_SUMMARY_CHARS = 140


def _store_path() -> Path:
    eris_home = os.environ.get("ERIS_HOME", "").strip()
    if eris_home:
        return Path(eris_home) / "memory" / "core" / "shared_threads.json"
    return Path.home() / "Documents" / "eris" / ".eris_home" / "memory" / "core" / "shared_threads.json"


def load_shared_threads() -> list[dict[str, Any]]:
    path = _store_path()
    try:
        if not path.is_file():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        items = raw.get("threads", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        return [dict(item) for item in items if isinstance(item, dict) and str(item.get("summary", "")).strip()]
    except Exception:
        return []


def remember_shared_thread(
    summary: str,
    *,
    tag: str = "inside_joke",
    now_epoch: float | None = None,
) -> dict[str, Any] | None:
    """Lưu một chuyện chung / inside joke ngắn gọn; tự chống trùng và giữ tối đa 8 mục."""
    clean = " ".join(str(summary or "").split()).strip()[:MAX_SUMMARY_CHARS]
    if len(clean) < 6:
        return None
    now = float(now_epoch if now_epoch is not None else time.time())
    items = load_shared_threads()
    folded = clean.casefold()
    for item in items:
        if str(item.get("summary", "")).strip().casefold() == folded:
            item["last_referenced_at"] = now
            _save(items)
            return item

    entry = {
        "id": f"thread:{uuid.uuid4().hex[:10]}",
        "summary": clean,
        "tag": str(tag or "inside_joke").strip()[:32],
        "created_at": now,
        "last_referenced_at": now,
    }
    items.append(entry)
    if len(items) > MAX_SHARED_THREADS:
        items.sort(key=lambda x: float(x.get("last_referenced_at") or x.get("created_at") or 0.0))
        items = items[-MAX_SHARED_THREADS:]
    _save(items)
    return entry


def _save(items: list[dict[str, Any]]) -> None:
    path = _store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"schema": "eris.shared_threads.v1", "threads": items}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def read_shared_threads_summary(*, now_epoch: float | None = None, max_items: int = 5) -> str:
    """Render danh sách chuyện chung cực gọn để đưa vào CharacterPortrait."""
    items = load_shared_threads()
    if not items:
        return ""
    now = float(now_epoch if now_epoch is not None else time.time())
    try:
        from core.temporal_context import humanize_time_distance
    except Exception:
        humanize_time_distance = None  # type: ignore[assignment]

    ordered = sorted(
        items,
        key=lambda x: float(x.get("last_referenced_at") or x.get("created_at") or 0.0),
        reverse=True,
    )[: max(1, int(max_items))]

    parts: list[str] = []
    for item in ordered:
        text = str(item.get("summary", "")).strip()
        ts = item.get("created_at") or item.get("last_referenced_at")
        when = humanize_time_distance(ts, now_epoch=now) if callable(humanize_time_distance) and ts else ""
        parts.append(f"[{when}] {text}" if when else text)
    if not parts:
        return ""
    return "Chuyện chung & inside jokes giữa hai người (chỉ nhắc khi thật tự nhiên, không ép): " + " | ".join(parts)


__all__ = [
    "load_shared_threads",
    "remember_shared_thread",
    "read_shared_threads_summary",
]
