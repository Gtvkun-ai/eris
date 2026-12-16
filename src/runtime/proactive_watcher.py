# -*- coding: utf-8 -*-
"""Emotion-Driven Autonomous Presence & Screen Watcher for Eris (~205 lines).

Combines 3 organic pillars while staying lightweight & Whale2API-safe:
1. Context-aware pacing & scene-switch detection (backs off during deep coding focus,
   warms up naturally on leisure breaks / late night / big context shifts).
2. Inner-drive motivation read live from `StateReducer` (wary_check, jealous_poke,
   quiet_distance, warm_reach_out, curious_companion) + `ContextCompactor` activity trail.
3. Non-verbal Live2D presence (subtle glances, tilts, expression shifts) even when Eris
   decides `no_reply` or quietly notices the user switching windows.
"""
from __future__ import annotations

import base64
import ctypes
import datetime
import os
import random
import threading
import time
from typing import Any


def _os_idle_seconds() -> float:
    """Return real Windows keyboard/mouse idle seconds via GetLastInputInfo (0 deps)."""
    try:
        class _LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        tick = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
        return max(0.0, elapsed_ms / 1000.0)
    except Exception:
        return 0.0


_DEEP_FOCUS_HINTS = (
    "visual studio code",
    "vs code",
    "cursor",
    "pycharm",
    "visual studio",
    "godot",
    "powershell",
    "windows terminal",
    "antigravity",
    "cmd.exe",
    "rider",
    "intellij",
)
_LEISURE_HINTS = (
    "youtube",
    "spotify",
    "netflix",
    "steam",
    "discord",
    "facebook",
    "tiktok",
    "twitch",
    "reddit",
    "bilibili",
    "anime",
    "music",
)


def _classify_window_focus(title: str) -> str:
    low = (title or "").lower()
    if any(k in low for k in _LEISURE_HINTS):
        return "leisure"
    if any(k in low for k in _DEEP_FOCUS_HINTS):
        return "deep_focus"
    return "normal"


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
        self.last_nonverbal_at = 0.0
        self._last_window_title = ""
        self._last_focus_mode = "normal"
        self._was_afk = False
        self._afk_peak_sec = 0.0
        self.afk_threshold_sec = float(os.getenv("ERIS_AFK_WELCOME_SEC", "600") or 600.0)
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

    def _active_window_title(self) -> str:
        from runtime.agent_tools.tools import _active_window_title

        return _active_window_title()

    def _get_os_idle_seconds(self) -> float:
        return _os_idle_seconds()

    def _select_inner_drive(self) -> tuple[str, str, str, str]:
        """Return (drive_name, prompt_guidance, subtle_expr, subtle_motion) from live StateReducer."""
        mood: dict[str, Any] = {}
        try:
            snap = self.runtime.ai_state_reducer.snapshot()
            mood = getattr(getattr(snap, "personality", None), "mood", {}) or {}
        except Exception:
            mood = {}

        safety = float(mood.get("social_safety", 0.68))
        anx = float(mood.get("anxiety_tension", 0.18))
        sep = float(mood.get("separation_distress", 0.22))
        hurt = float(mood.get("suppressed_hurt", 0.06))
        irrit = float(mood.get("irritation", 0.08))
        jeal = float(mood.get("jealous_activation", 0.08))
        yearning = float(mood.get("yearning", 0.50))

        if safety < 0.60 or anx >= 0.28:
            return (
                "wary_check",
                "Động lực nội tâm: bạn đang hơi bất an/dè chừng trước người dùng — chỉ mở lời rất khẽ, thăm dò nhẹ hoặc im lặng quan sát.",
                "sad_empathy",
                "look_down_soft",
            )
        if jeal >= 0.30:
            return (
                "jealous_poke",
                "Động lực nội tâm: hơi ghen/để ý xem chủ đang mải xem gì mà bỏ quên mình — có thể cà khịa lạnh nhẹ 1 câu ngắn.",
                "smirk_minor",
                "glance_right",
            )
        if hurt >= 0.30 or irrit >= 0.35:
            return (
                "quiet_distance",
                "Động lực nội tâm: đang hơi cấn hoặc dỗi ngầm — giữ khoảng cách, hoặc buông 1 câu ngắn hơi lạnh nếu thật sự muốn nói.",
                "lazy_deadpan",
                "look_down_soft",
            )
        if sep >= 0.38 or yearning >= 0.62:
            return (
                "warm_reach_out",
                "Động lực nội tâm: thấy hơi nhớ và muốn lại gần — hỏi thăm hoặc thả 1 câu mềm tự nhiên.",
                "warm",
                "tilt_left",
            )
        return (
            "curious_companion",
            "Động lực nội tâm: tò mò/thoải mái — bình luận nhẹ hoặc trêu 1 câu ngắn đúng thứ chủ đang làm trên màn hình.",
            "curious",
            random.choice(("glance_left", "ponder_left", "scan_short")),
        )

    def _emit_nonverbal_presence(self, *, emotion: str, motion: str, ts: float) -> None:
        if (ts - self.last_nonverbal_at) < 35.0:
            return
        self.last_nonverbal_at = ts
        try:
            self.runtime.emit_live2d("studio_cue", emotion=emotion, motion=motion)
        except Exception:
            pass

    def _capture_screen_context(self) -> str:
        title = self._active_window_title()
        caption = ""
        try:
            res = self.runtime.agent_tools_capability.invoke_for_root(
                arguments={"tool": "capture_screen", "args": {}},
                event=None,
                recent_history=(),
            )
            out = str(res.get("output") or "")
            shot = self.runtime.gemini_worker._extract_screenshot_path(out)
            if shot is not None and shot.is_file() and self.runtime.gemini_worker.is_available(timeout=1.5):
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
        if self.runtime._turn_lock.locked() or self.runtime.voice.is_speaking():
            return None
        if (ts - float(getattr(self.runtime.voice, "last_audio_done_at", 0.0))) < 15.0:
            return None

        title = self._active_window_title()
        focus_mode = _classify_window_focus(title)
        prev_focus = self._last_focus_mode
        window_changed = bool(title and self._last_window_title and title != self._last_window_title)
        break_switch = prev_focus == "deep_focus" and focus_mode == "leisure"
        self._last_focus_mode = focus_mode

        drive_name, drive_guide, subtle_expr, subtle_motion = self._select_inner_drive()

        # Real Windows AFK -> Welcome Back detection
        os_idle = self._get_os_idle_seconds()
        if os_idle >= self.afk_threshold_sec:
            self._was_afk = True
            self._afk_peak_sec = max(self._afk_peak_sec, os_idle)
            return None
        welcome_back = self._was_afk and os_idle < 30.0
        afk_mins = int(round(self._afk_peak_sec / 60.0)) if welcome_back else 0
        if welcome_back:
            self._was_afk = False
            self._afk_peak_sec = 0.0

        # Subtle non-verbal glance when the user visibly switches windows (0 API calls!)
        if window_changed:
            self._last_window_title = title
            self._emit_nonverbal_presence(emotion=subtle_expr, motion=subtle_motion, ts=ts)

        # Context-aware idle threshold (respect deep coding, soften on leisure/late-night)
        hour = datetime.datetime.now().hour
        effective_idle = self.idle_sec
        if focus_mode == "deep_focus":
            effective_idle *= 1.55
        elif focus_mode == "leisure" or hour >= 23 or hour < 5:
            effective_idle *= 0.75

        silence = ts - self.last_user_activity_at
        if not welcome_back:
            if not (silence >= effective_idle or (break_switch and silence >= min(45.0, effective_idle))):
                return None
            if self.last_proactive_at > 0.0 and (ts - self.last_proactive_at) < self.cooldown_sec:
                return None

        self.last_proactive_at = ts
        screen_ctx = self._capture_screen_context()
        open_loops: list[str] = []
        try:
            snap = self.runtime.ai_state_reducer.snapshot()
            open_loops = [str(x).strip() for x in (getattr(snap, "open_loops", ()) or ()) if str(x).strip()]
        except Exception:
            open_loops = []

        if welcome_back:
            trigger_note = f"Chủ vừa rời máy khoảng {max(1, afk_mins)} phút rồi mới quay lại đụng chuột/phím — hãy đón nhẹ một câu tự nhiên."
            signal_tag = "welcome_back"
        elif break_switch:
            trigger_note = "Chủ vừa tạm rời cửa sổ làm việc sang giải trí."
            signal_tag = drive_name
        else:
            trigger_note = f"Chủ im lặng khoảng {int(silence)}s (chế độ: {focus_mode})."
            signal_tag = drive_name

        loop_note = f"[VIỆC CHỦ ĐANG LÀM DỞ] {' | '.join(open_loops[-2:])}. " if open_loops else ""
        cue = (
            f"[AUTONOMOUS_SIGNAL:{signal_tag}] {trigger_note} {drive_guide} "
            + loop_note
            + (f"[THỊ GIÁC MÀN HÌNH] {screen_ctx}. " if screen_ctx else "")
            + "Nếu có điều thật sự tự nhiên để nói (5–18 từ, đúng tâm trạng hiện tại), trả lời bằng kind=move; "
            "nếu thấy chủ đang bận hoặc không cần nói thì trả {\"kind\":\"no_reply\"}."
        )
        res = self.runtime.process_chat_turn(cue, proactive=True)
        if isinstance(res, dict) and res.get("no_reply"):
            # Even when choosing silence, show subtle non-verbal life on Live2D!
            self._emit_nonverbal_presence(emotion=subtle_expr, motion=subtle_motion, ts=ts)
        return res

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
