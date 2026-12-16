# -*- coding: utf-8 -*-
"""Lightweight Proactive Idle + Gemini Docker Screen Watcher for Eris (~115 lines).

Respects user focus and AGENTS.md rate limits:
- Only triggers after sustained silence (default 180s) with a cooldown (default 240s).
- Uses Gemini Docker (`gemini-4-hydrogen`) to describe the current screen in 1 sentence
  when available; gracefully falls back to active window title if offline.
- DeepSeek decides whether to drop 1 short natural comment OR return `kind: "no_reply"`.
"""
from __future__ import annotations

import base64
import os
import random
import threading
import time
from pathlib import Path
from typing import Any


class ProactiveWatcher:
    def __init__(
        self,
        runtime: Any,
        *,
        enabled: bool | None = None,
        idle_sec: float | None = None,
        cooldown_sec: float | None = None,
    ) -> None:
        self.runtime = runtime
        env_en = str(os.getenv("ERIS_PROACTIVE_ENABLED", "1") or "1").strip().lower()
        self.enabled = (env_en not in {"0", "false", "no", "off"}) if enabled is None else bool(enabled)
        self.idle_sec = float(
            idle_sec if idle_sec is not None else (os.getenv("ERIS_PROACTIVE_IDLE_SEC", "180") or 180.0)
        )
        self.cooldown_sec = float(
            cooldown_sec if cooldown_sec is not None else (os.getenv("ERIS_PROACTIVE_COOLDOWN_SEC", "240") or 240.0)
        )
        self.last_user_activity_at = time.monotonic()
        self.last_proactive_at = 0.0
        self._last_window_title = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def mark_user_activity(self) -> None:
        self.last_user_activity_at = time.monotonic()

    def start(self) -> None:
        if not self.enabled or self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="eris-proactive-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _capture_screen_context(self) -> str:
        from runtime.agent_tools.tools import _active_window_title

        title = _active_window_title()
        caption = ""
        try:
            res = self.runtime.agent_tools_capability.invoke_for_root(
                arguments={"tool": "capture_screen", "args": {}},
                event=None,
                recent_history=(),
            )
            out = str(res.get("output") or "")
            shot = self.runtime.gemini_worker._extract_screenshot_path(out)
            if shot is not None and shot.is_file():
                b64 = base64.b64encode(shot.read_bytes()).decode("ascii")
                caption = self.runtime.gemini_worker._call_gemini(
                    [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "Mô tả ĐÚNG 1 câu ngắn tiếng Việt (dưới 25 từ) người dùng đang làm/xem/chơi gì trên màn hình này.",
                                },
                                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                            ],
                        }
                    ]
                )[:220]
                try:
                    shot.unlink(missing_ok=True)
                except Exception:
                    pass
        except Exception:
            caption = ""

        parts = []
        if title:
            parts.append(f"Cửa sổ đang mở: {title}")
        if caption:
            parts.append(f"Màn hình hiện tại: {caption}")
            if hasattr(self.runtime, "context_compactor"):
                self.runtime.context_compactor.record_screen_caption(caption)
        self._last_window_title = title
        return " | ".join(parts)

    def tick_once(self, *, now: float | None = None) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        ts = time.monotonic() if now is None else float(now)
        if (ts - self.last_user_activity_at) < self.idle_sec:
            return None
        if self.last_proactive_at > 0.0 and (ts - self.last_proactive_at) < self.cooldown_sec:
            return None
        if self.runtime._turn_lock.locked() or self.runtime.voice.is_speaking():
            return None
        if (ts - float(getattr(self.runtime.voice, "last_audio_done_at", 0.0))) < 15.0:
            return None

        self.last_proactive_at = ts
        screen_ctx = self._capture_screen_context()
        cue = (
            "[AUTONOMOUS_SIGNAL] Người dùng vừa im lặng một lúc. "
            + (f"[THỊ GIÁC MÀN HÌNH] {screen_ctx}. " if screen_ctx else "")
            + "Nếu có điều thú vị hoặc muốn hỏi thăm/trêu nhẹ (5–15 từ tự nhiên), trả lời bằng kind=move; "
            "nếu người dùng đang tập trung hoặc không có gì đáng nói thì trả {\"kind\":\"no_reply\"}."
        )
        return self.runtime.process_chat_turn(cue, proactive=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            # Poll gently every 15-25s (zero busy-wait)
            self._stop.wait(timeout=random.uniform(15.0, 25.0))
            if self._stop.is_set():
                break
            try:
                self.tick_once()
            except Exception as exc:
                print(f"[Eris][Proactive][WARN] {exc}", flush=True)
