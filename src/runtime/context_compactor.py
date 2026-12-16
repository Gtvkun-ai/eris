# -*- coding: utf-8 -*-
"""Lightweight Gemini Context Compactor & Desktop Activity Observer (~135 lines).

Keeps Eris continuously aware of:
1. Rolling chat summary (compacts older turns before they roll off short-term history).
2. Desktop activity trail & Gemini-compacted activity digest (what the user has been
   doing across apps/windows over the last 10-30 minutes), injected into every chat turn
   while keeping the DeepSeek payload compact and well below the 64 KB limit.
"""
from __future__ import annotations

import datetime
import json
import os
import threading
import time
from pathlib import Path
from typing import Any


class ContextCompactor:
    def __init__(
        self,
        runtime: Any,
        *,
        state_path: Path | None = None,
        sample_interval_sec: float = 25.0,
        digest_interval_sec: float = 180.0,
    ) -> None:
        self.runtime = runtime
        self.state_path = state_path or (runtime.home / "context_digest.json")
        self.sample_interval_sec = max(5.0, float(sample_interval_sec))
        self.digest_interval_sec = max(30.0, float(digest_interval_sec))

        self._lock = threading.Lock()
        self.session_summary: str = ""
        self.activity_digest: str = ""
        self.last_screen_caption: str = ""
        self._window_trail: list[dict[str, Any]] = []
        self._last_digest_at: float = 0.0
        self._dirty_switches: int = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._load_state()

    def _load_state(self) -> None:
        if not self.state_path.is_file():
            return
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.session_summary = str(data.get("session_summary") or "").strip()[:700]
                self.activity_digest = str(data.get("activity_digest") or "").strip()[:320]
        except Exception:
            pass

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "session_summary": self.session_summary[:700],
                "activity_digest": self.activity_digest[:320],
                "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            }
            self.state_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def start(self) -> None:
        enabled = (os.getenv("ERIS_CONTEXT_OBSERVER", "1") or "1").strip().lower()
        if enabled in {"0", "false", "no", "off"} or self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="eris-context-compactor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def sample_active_window(self, title: str | None = None) -> str:
        if title is None:
            from runtime.agent_tools.tools import _active_window_title

            title = _active_window_title()
        clean = " ".join((title or "").split()).strip()[:110]
        if not clean:
            return ""
        now = time.time()
        with self._lock:
            if self._window_trail and self._window_trail[-1]["title"] == clean:
                self._window_trail[-1]["last_ts"] = now
            else:
                self._window_trail.append({"title": clean, "first_ts": now, "last_ts": now})
                if len(self._window_trail) > 10:
                    self._window_trail = self._window_trail[-10:]
                self._dirty_switches += 1
        return clean

    def record_screen_caption(self, caption: str) -> None:
        clean = " ".join((caption or "").split()).strip()[:220]
        if not clean:
            return
        with self._lock:
            self.last_screen_caption = clean

    def compact_history_async(self, dropped_messages: list[dict[str, Any]]) -> None:
        if not dropped_messages:
            return
        snapshot = list(dropped_messages)

        def _worker() -> None:
            self.compact_history_sync(snapshot)

        threading.Thread(target=_worker, name="eris-history-compact", daemon=True).start()

    def compact_history_sync(self, dropped_messages: list[dict[str, Any]]) -> str:
        if not dropped_messages or not self.runtime.gemini_worker.is_available(timeout=1.5):
            return self.session_summary
        transcript = "\n".join(
            f"{m.get('role', 'user')}: {str(m.get('content') or '')[:260]}" for m in dropped_messages
        )
        with self._lock:
            prev = self.session_summary
        prompt = (
            "Biên gọn mạch trò chuyện sau giữa chủ và Eris thành 1 đoạn tóm tắt tiếng Việt thật ngắn "
            "(tối đa 4 câu, dưới 450 ký tự): giữ lại chủ đề chính, điều chủ đang làm, cảm xúc/mối quan hệ hiện tại, "
            "bỏ qua lời xã giao rườm rà.\n"
            + (f"Tóm tắt cũ trước đó:\n{prev}\n\n" if prev else "")
            + f"Đoạn hội thoại mới trôi qua:\n{transcript[:2400]}"
        )
        try:
            summary = self.runtime.gemini_worker._call_gemini([{"role": "user", "content": prompt}])
            clean = " ".join((summary or "").split()).strip()[:650]
            if clean:
                with self._lock:
                    self.session_summary = clean
                self._save_state()
                return clean
        except Exception:
            pass
        return self.session_summary

    def compact_activity_sync(self) -> str:
        with self._lock:
            trail = list(self._window_trail[-8:])
            caption = self.last_screen_caption
            prev = self.activity_digest
        if not trail and not caption:
            return self.activity_digest
        if not self.runtime.gemini_worker.is_available(timeout=1.5):
            return self.activity_digest

        lines = []
        for item in trail:
            hhmm = datetime.datetime.fromtimestamp(item["first_ts"]).strftime("%H:%M")
            dur_min = max(1, int(round((item["last_ts"] - item["first_ts"]) / 60.0)))
            lines.append(f"- {hhmm} ({dur_min}p): {item['title']}")
        prompt = (
            "Từ chuỗi cửa sổ chủ vừa mở gần đây trên Windows, hãy biên gọn thành ĐÚNG 1–2 câu tiếng Việt "
            "(dưới 220 ký tự) mô tả ngắn gọn chủ đang tập trung làm gì.\n"
            + (f"Tóm tắt trước: {prev}\n" if prev else "")
            + (f"Ảnh màn hình gần nhất: {caption}\n" if caption else "")
            + "Chuỗi cửa sổ:\n"
            + "\n".join(lines)
        )
        try:
            digest = self.runtime.gemini_worker._call_gemini([{"role": "user", "content": prompt}])
            clean = " ".join((digest or "").split()).strip()[:280]
            if clean:
                with self._lock:
                    self.activity_digest = clean
                    self._dirty_switches = 0
                self._save_state()
                return clean
        except Exception:
            pass
        return self.activity_digest

    def _loop(self) -> None:
        while not self._stop.wait(self.sample_interval_sec):
            try:
                self.sample_active_window()
                now = time.monotonic()
                if self._dirty_switches >= 2 and (now - self._last_digest_at) >= self.digest_interval_sec:
                    self._last_digest_at = now
                    self.compact_activity_sync()
            except Exception:
                pass

    def render_prompt_block(self, *, max_chars: int = 950) -> str:
        current = self.sample_active_window()
        with self._lock:
            summary = self.session_summary
            digest = self.activity_digest
            caption = self.last_screen_caption
            recent_titles = [w["title"] for w in self._window_trail[-4:]]

        lines: list[str] = []
        if current:
            lines.append(f"- Cửa sổ đang mở: {current}")
        if digest:
            lines.append(f"- Bối cảnh hoạt động gần đây: {digest}")
        elif len(recent_titles) >= 2:
            lines.append(f"- Chuỗi app vừa dùng: {' → '.join(recent_titles)}")
        if caption:
            lines.append(f"- Nhìn thấy gần nhất trên màn hình: {caption}")
        if summary:
            lines.append(f"- Mạch trò chuyện trước đó: {summary}")
        if not lines:
            return ""
        block = "[NGỮ CẢNH ĐÃ BIÊN GỌN (Gemini Observer)]\n" + "\n".join(lines)
        return block[:max_chars]
