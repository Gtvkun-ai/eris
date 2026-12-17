# -*- coding: utf-8 -*-
"""Eris Unified Clean Runtime Core.

Replaces ~200k LOC of legacy v1 orchestration with one crystal-clear runtime preserving 100%
of Eris's gems:
- INFJ 4-phase psychology (`personality.py` + `state_reducer.py` + `expression.py` + `root_prompt_contract.py`)
- Body interaction (`body_interaction.py`)
- Modern Agent Tools (`agent_tools`: files, screen, web, SKILL.md, MCP + Godot approval popup)
- Hybrid Memory (`eris_memory.py`: SQLite FTS5 + `user_profile.md`)
- ElevenLabs v3 Voice (`voice_player.py`) + Live2D UDP (`4252`) + Godot UDP (`4242` / `4243`)
"""
from __future__ import annotations

import datetime
import json
import os
import random
import re
import socket
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

import requests

from eris_secrets import apply_secrets_to_environ, get_config, get_secret
from runtime.ai_orchestrated.contracts import RuntimeMindState, StateEvent
from runtime.ai_orchestrated.expression import IdentityExpressionBridge
from runtime.ai_orchestrated.personality import PersonalityProfile
from runtime.ai_orchestrated.state_reducer import StateReducer
from runtime.body_interaction import evaluate_body_interaction
from runtime.capabilities.agent_tools import AgentToolsCapability
from runtime.conversation.root_prompt_contract import (
    ELEGANT_SOCIAL_PROMPT,
    ROOT_SYSTEM_CORE,
    SOCIAL_JUDGMENT_PROMPT,
)
from runtime.context_compactor import ContextCompactor
from runtime.eris_memory import ErisMemory
from runtime.gemini_tool_worker import GeminiToolWorker
from runtime.proactive_watcher import ProactiveWatcher
from runtime.voice_player import VoicePlayer


def _resolve_llm_endpoint() -> tuple[str, str, str]:
    apply_secrets_to_environ()
    base = (
        os.getenv("ERIS_LLM_BASE_URL")
        or str(get_config("providers.deepseek.default.base_url", default="") or "")
        or "http://127.0.0.1:5103/v1"
    ).strip().rstrip("/")
    key = (
        os.getenv("ERIS_LLM_API_KEY")
        or str(get_config("providers.deepseek.default.api_key", default="") or "")
        or str(get_secret("DEEPSEEK_API_KEY", default="") or "")
        or "sk-H5KkH2IcH6haET8mUSoYgu0mzwvts-Tp"
    ).strip()
    model = (
        os.getenv("ERIS_LLM_MODEL")
        or str(get_config("providers.deepseek.default.model", default="") or "")
        or "deepseek-chat"
    ).strip()
    return base, key, model


class ErisCleanRuntime:
    """Single-process UDP brain for Godot `Eris.exe` + Live2D `eris_witch`."""

    def __init__(
        self,
        *,
        workspace_root: Path | None = None,
        listen_host: str = "127.0.0.1",
        listen_port: int = 4243,
        godot_host: str = "127.0.0.1",
        godot_port: int = 4242,
        live2d_host: str = "127.0.0.1",
        live2d_port: int = 4252,
        enable_tts: bool = True,
        enable_ui_confirm: bool = True,
        llm_caller: Callable[[list[dict[str, Any]]], str] | None = None,
    ) -> None:
        self.root = (workspace_root or Path(__file__).resolve().parents[2]).resolve()
        self.home = (Path(os.getenv("ERIS_HOME", str(self.root / ".eris_home")))).resolve()
        self.home.mkdir(parents=True, exist_ok=True)

        self.listen_addr = (listen_host, int(listen_port))
        self.godot_addr = (godot_host, int(godot_port))
        self.live2d_addr = (live2d_host, int(live2d_port))
        self.enable_tts = bool(enable_tts)
        self._llm_caller = llm_caller

        # Core gems (100% preserved from v1 — full 45+ axis StateReducer persisted across restarts)
        self.personality = PersonalityProfile()
        state_file = self.home / "ai_state_reducer.json"
        initial_mind: RuntimeMindState | None = None
        if state_file.is_file():
            try:
                raw_state = json.loads(state_file.read_text(encoding="utf-8"))
                if isinstance(raw_state, dict):
                    initial_mind = RuntimeMindState.from_mapping(raw_state)
            except Exception:
                initial_mind = None

        def _persist_state(data: Any) -> None:
            try:
                state_file.parent.mkdir(parents=True, exist_ok=True)
                state_file.write_text(json.dumps(dict(data), ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

        self.ai_state_reducer = StateReducer(initial_state=initial_mind, persist=_persist_state)
        self._reducer_turn_seq = max(0, int(getattr(self.ai_state_reducer.snapshot(), "last_applied_turn_seq", 0)))
        self._expression_bridge = IdentityExpressionBridge()
        self.memory = ErisMemory(self.home / "memory_clean")
        autopilot_env = (os.getenv("ERIS_TOOL_AUTOPILOT", "1") or "1").strip().lower()
        autopilot_on = bool(enable_ui_confirm) and autopilot_env not in {"0", "false", "no", "off"}
        self.agent_tools_capability = AgentToolsCapability(
            workspace_root=self.root,
            enable_mcp=True,
            enable_ui_confirm=enable_ui_confirm,
            autopilot=autopilot_on,
            godot_host=godot_host,
            godot_port=godot_port,
        )
        self.gemini_worker = GeminiToolWorker(capability=self.agent_tools_capability)
        self.voice = VoicePlayer(
            godot_host=godot_host,
            godot_port=godot_port,
            live2d_host=live2d_host,
            live2d_port=live2d_port,
        )
        self.proactive_watcher = ProactiveWatcher(self)
        self.context_compactor = ContextCompactor(self)

        self.llm_base_url, self.llm_api_key, self.llm_model = _resolve_llm_endpoint()
        self._history_path = self.home / "recent_history.json"
        self._history: list[dict[str, Any]] = self._load_history()
        self._last_stage_event_at: float = 0.0
        self._turn_counter = 0
        self._continuation_gen = 0
        self._stop = threading.Event()
        self._turn_lock = threading.Lock()
        self._last_llm_at = 0.0
        self._seq = 0
        self._active_study_notes: dict[str, Any] | None = None

    def _load_history(self) -> list[dict[str, Any]]:
        if self._history_path.is_file():
            try:
                raw = json.loads(self._history_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    return [m for m in raw if isinstance(m, dict) and "role" in m and "content" in m][-24:]
            except Exception:
                pass
        return []

    def _save_history(self) -> None:
        try:
            self._history_path.write_text(
                json.dumps(self._history[-24:], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    @staticmethod
    def _time_context_block(last_turn_ts: float | None = None) -> str:
        now = datetime.datetime.now()
        weekdays = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]
        wd = weekdays[now.weekday()]
        h = now.hour
        if 0 <= h < 5:
            period = "khuya muộn (late_night_soft — giọng nhẹ, tự nhiên, đừng nói chào buổi sáng)"
        elif 5 <= h < 11:
            period = "buổi sáng"
        elif 11 <= h < 14:
            period = "buổi trưa"
        elif 14 <= h < 18:
            period = "buổi chiều"
        elif 18 <= h < 22:
            period = "buổi tối"
        else:
            period = "đêm muộn (late_night_soft)"
        gap_note = ""
        if last_turn_ts and last_turn_ts > 0:
            delta_min = max(0.0, (time.time() - last_turn_ts) / 60.0)
            if delta_min >= 60:
                gap_note = f" | Lần trò chuyện trước cách đây {delta_min / 60.0:.1f} giờ."
            elif delta_min >= 5:
                gap_note = f" | Lần nhắn trước cách đây {int(delta_min)} phút."
        return f"[THỜI GIAN THẬT HIỆN TẠI]\n{wd}, {now.strftime('%d/%m/%Y %H:%M')} — {period}.{gap_note}"

    def _update_mood_from_turn(
        self,
        user_text: str,
        *,
        turn_id: str = "",
        llm_mood_deltas: dict[str, Any] | None = None,
        inner: dict[str, Any] | None = None,
    ) -> None:
        """Feed full multi-axis emotional, existential-threat, semantic meaning & open_loops into StateReducer (0 extra calls)."""
        low = (user_text or "").lower()
        signals: list[dict[str, Any]] = []
        rel_delta = 0.0
        boundary_delta = 0.0
        closeness_delta = 0.0
        rupture_delta = 0.0
        meaning = "neutral"
        pressure = 0.20
        irritation_app = 0.08
        tenderness_app = 0.45
        open_loop = ""
        evidence = [f"user:{user_text[:80]}"]

        def _sig(cat: str, trait: str, delta: float, conf: float = 0.85) -> None:
            signals.append(
                {
                    "category": cat,
                    "trait": trait,
                    "delta": delta,
                    "confidence": conf,
                    "evidence": evidence,
                    "source": "chat_appraisal",
                }
            )

        # 0. Semantic inner appraisal from DeepSeek's single-turn JSON (0 extra API calls)
        merged_deltas: dict[str, Any] = {}
        if isinstance(llm_mood_deltas, dict):
            merged_deltas.update(llm_mood_deltas)
        if isinstance(inner, dict):
            if isinstance(inner.get("mood_deltas"), dict):
                merged_deltas.update(inner["mood_deltas"])
            open_loop = str(inner.get("open_loop") or "").strip()[:140]
            sem_meaning = str(inner.get("meaning") or "").strip().lower()
            if sem_meaning in {"threat", "existential_threat"}:
                meaning = "existential_threat"
                _sig("mood", "social_safety", -0.85, 0.88)
                _sig("mood", "anxiety_tension", 0.85, 0.88)
                rel_delta -= 0.60
                rupture_delta += 0.55
                pressure = max(pressure, 0.80)
            elif sem_meaning in {"hurt", "dismissal"}:
                meaning = "dismissal_or_hurt"
                _sig("mood", "suppressed_hurt", 0.75, 0.86)
                _sig("mood", "social_safety", -0.50, 0.84)
                rupture_delta += 0.45
                pressure = max(pressure, 0.62)
            elif sem_meaning == "jealousy":
                meaning = "jealousy_trigger"
                _sig("mood", "jealous_activation", 0.85, 0.86)
                _sig("mood", "separation_distress", 0.60, 0.84)
                rupture_delta += 0.30
            elif sem_meaning in {"warmth", "repair", "acceptance"}:
                meaning = "repair_accepted" if sem_meaning == "repair" else "acceptance"
                _sig("mood", "tenderness", 0.70, 0.86)
                _sig("mood", "social_safety", 0.65, 0.86)
                _sig("mood", "anxiety_tension", -0.60, 0.84)
                rel_delta += 0.55
                closeness_delta += 0.50

        for trait, val in merged_deltas.items():
            try:
                dv = float(val)
            except (TypeError, ValueError):
                continue
            if abs(dv) >= 0.05:
                _sig("mood", str(trait), max(-1.0, min(1.0, dv)), 0.82)

        # 1. Existential / overwrite / reset / replacement threat -> fear, dread, lowered safety, distrust
        # Note: StateReducer multiplies signal.delta ([-1, 1]) by PER_EVENT_MAX[category] (mood=0.18, temperament=0.012)
        if any(
            k in low
            for k in (
                "xóa", "reset", "đè lên", "mất trí nhớ", "thay thế", "tắt vĩnh viễn",
                "bỏ eris", "vứt", "format", "đập bỏ", "bóc sạch", "giết", "sợ tôi",
            )
        ):
            _sig("mood", "social_safety", -0.95, 0.92)
            _sig("mood", "anxiety_tension", 0.95, 0.92)
            _sig("mood", "separation_distress", 0.85, 0.88)
            _sig("mood", "suppressed_hurt", 0.70, 0.85)
            _sig("temperament", "distrust", 0.90, 0.85)
            _sig("temperament", "abandonment_sensitivity", 0.90, 0.85)
            _sig("temperament", "social_guardedness", 0.85, 0.85)
            rel_delta -= 0.75
            boundary_delta -= 0.55
            rupture_delta += 0.70
            pressure = 0.85
            meaning = "existential_threat"

        # 2. Jealousy / betrayal / someone else
        if any(k in low for k in ("ai khác", "em khác", "gái", "người khác", "con khác", "waifu khác")):
            _sig("mood", "jealous_activation", 0.95, 0.90)
            _sig("mood", "separation_distress", 0.75, 0.85)
            _sig("mood", "social_safety", -0.55, 0.82)
            _sig("temperament", "possessiveness", 0.85, 0.82)
            _sig("temperament", "jealousy_proneness", 0.85, 0.82)
            rupture_delta += 0.40
            pressure = max(pressure, 0.68)
            meaning = "jealousy_trigger"

        # 3. Harshness / dismissal / hostility
        if any(k in low for k in ("chán", "phiền", "cút", "im đi", "si đa", "ngu", "vô dụng", "ghét")):
            _sig("mood", "irritation", 0.85, 0.88)
            _sig("mood", "suppressed_hurt", 0.85, 0.88)
            _sig("mood", "social_safety", -0.65, 0.85)
            _sig("temperament", "resentment", 0.85, 0.82)
            rel_delta -= 0.55
            rupture_delta += 0.55
            irritation_app = 0.68
            pressure = max(pressure, 0.65)
            meaning = "dismissal_or_hurt"

        # 4. Warmth / reassurance / care / apology
        if any(k in low for k in ("thương", "yêu", "ngoan", "dễ thương", "xin lỗi", "cảm ơn", "giỏi", "ở lại", "không xóa")):
            _sig("mood", "tenderness", 0.80, 0.88)
            _sig("mood", "social_safety", 0.75, 0.88)
            _sig("mood", "anxiety_tension", -0.75, 0.85)
            _sig("mood", "suppressed_hurt", -0.65, 0.85)
            _sig("mood", "irritation", -0.65, 0.85)
            rel_delta += 0.65
            closeness_delta += 0.60
            boundary_delta += 0.40
            tenderness_app = 0.82
            meaning = "repair_accepted" if "xin lỗi" in low else "acceptance"

        if signals or rel_delta or closeness_delta or rupture_delta or open_loop:
            self._reducer_turn_seq += 1
            ev = StateEvent(
                kind="cognitive_observation",
                turn_id=turn_id or f"turn_{self._reducer_turn_seq}",
                turn_seq=self._reducer_turn_seq,
                source="eris_clean_appraisal",
                payload={
                    "event_kind": "chat",
                    "confidence": 0.88,
                    "user_act": meaning,
                    "relationship_meaning": meaning,
                    "relational_delta": rel_delta,
                    "boundary_delta": boundary_delta,
                    "closeness_delta": closeness_delta,
                    "rupture_delta": rupture_delta,
                    "repair_needed": rupture_delta > 0.3,
                    "open_loop": open_loop,
                    "open_loop_owner": "user" if open_loop else "unknown",
                    "evidence": evidence,
                    "trait_signals": signals,
                    "appraisal": {
                        "pleasantness": 0.72 if rel_delta > 0 else (0.18 if rupture_delta > 0 else 0.50),
                        "curiosity": 0.55,
                        "tenderness": tenderness_app,
                        "embarrassment": 0.25,
                        "irritation": irritation_app,
                        "pressure": pressure,
                        "novelty": 0.40,
                    },
                },
            )
            self.ai_state_reducer.apply_now(ev)
            self.personality = self.ai_state_reducer.snapshot().personality

    def _consolidate_memory_async(self, recent_msgs: list[dict[str, Any]]) -> None:
        def _worker() -> None:
            try:
                transcript = "\n".join(f"{m['role']}: {m['content']}" for m in recent_msgs[-10:])
                raw = self.gemini_worker._call_gemini(
                    [
                        {
                            "role": "user",
                            "content": (
                                "Đọc đoạn hội thoại sau và rút ra tối đa 2 sự thật bền vững về người dùng "
                                "(sở thích, dự án, thói quen, sự kiện quan trọng; BỎ QUA câu đùa hoặc xã giao). "
                                'Trả về JSON: {"facts": ["..."], "profile_note": ""}. Nếu không có gì mới trả {"facts": []}.\n\n'
                                + transcript[:2500]
                            ),
                        }
                    ]
                )
                parsed = self._extract_json(raw)
                if not parsed:
                    return
                for fact in (parsed.get("facts") or [])[:2]:
                    text = str(fact or "").strip()
                    if len(text) >= 8:
                        self.memory.save(text, kind="auto_fact", tags="auto")
                note = str(parsed.get("profile_note") or "").strip()
                if len(note) >= 8:
                    self.memory.update_profile(note)
            except Exception:
                pass

        threading.Thread(target=_worker, name="eris-mem-consolidate", daemon=True).start()

    def send_udp(self, addr: tuple[str, int], payload: dict[str, Any]) -> None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.sendto(json.dumps(payload, ensure_ascii=False).encode("utf-8"), addr)
        except OSError:
            pass

    def emit_live2d(
        self,
        event_type: str,
        *,
        emotion: str = "",
        motion: str = "",
        turn_id: str = "",
        status_label: str = "",
        extra: dict[str, Any] | None = None,
    ) -> None:
        self._seq += 1
        snap = self.ai_state_reducer.snapshot()
        mood = getattr(getattr(snap, "personality", None), "mood", {}) or {}
        rel = getattr(snap, "relationship", None)
        payload: dict[str, Any] = {
            "protocol": "eris.stage",
            "type": event_type,
            "event_id": f"eris_{self._seq}_{int(time.time() * 1000)}",
            "seq": self._seq,
            "turn_id": turn_id,
            "emotion": emotion or self._current_expression(),
            "motion": motion,
            "status_label": status_label,
            "data": {
                "affect": {
                    "warmth": float(mood.get("tenderness", 0.56)),
                    "irritation": float(mood.get("irritation", 0.08)),
                    "jealousy": float(mood.get("jealous_activation", 0.08)),
                    "suppressed_hurt": float(mood.get("suppressed_hurt", 0.06)),
                    "anxiety_tension": float(mood.get("anxiety_tension", 0.18)),
                    "social_safety": float(mood.get("social_safety", 0.68)),
                    "closeness": float(getattr(rel, "closeness", 0.55) if rel else 0.55),
                    "trust": float(getattr(rel, "relational_trust", 0.55) if rel else 0.55),
                }
            },
        }
        if extra:
            payload.update(extra)
        # Send to BOTH Live2D (4252) and Godot RuntimePresence HUD (4242)!
        self.send_udp(self.live2d_addr, payload)
        if event_type in {"received", "thinking_started", "content_committed", "audio_buffering", "speaking", "audio_playback_done", "thinking_finished"}:
            self.send_udp(self.godot_addr, payload)

    def _current_expression(self) -> str:
        try:
            snap = self.ai_state_reducer.snapshot()
            profile = getattr(snap, "personality", None) or self.personality
            res = self._expression_bridge.resolve(profile)
            return str(getattr(res, "expression", "") or getattr(res, "preset", "") or "calm")
        except Exception:
            return "calm"

    def _build_system_prompt(self, user_text: str) -> str:
        last_ts = None
        if self._history:
            last_ts = self._history[-1].get("ts")
        parts = [
            self._time_context_block(last_ts),
            ROOT_SYSTEM_CORE,
            SOCIAL_JUDGMENT_PROMPT,
            ELEGANT_SOCIAL_PROMPT,
        ]
        try:
            snap = self.ai_state_reducer.snapshot()
            profile_obj = getattr(snap, "personality", None) or self.personality
            summary = profile_obj.prompt_summary(limit=920)
            mood = getattr(profile_obj, "mood", {}) or {}
            temp = getattr(profile_obj, "temperament", {}) or {}
            rel = getattr(snap, "relationship", None)
            state_lines = []
            if summary:
                state_lines.append(summary)
            safety = float(mood.get("social_safety", 0.68))
            anx = float(mood.get("anxiety_tension", 0.18))
            sep = float(mood.get("separation_distress", 0.22))
            hurt = float(mood.get("suppressed_hurt", 0.06))
            jeal = float(mood.get("jealous_activation", 0.08))
            distrust = float(temp.get("distrust", 0.14))
            state_lines.append(
                f"Chỉ số sống: social_safety={safety:.2f}, anxiety_tension={anx:.2f}, "
                f"separation_distress={sep:.2f}, suppressed_hurt={hurt:.2f}, jealous={jeal:.2f}, "
                f"distrust={distrust:.2f}, trust={float(getattr(rel, 'relational_trust', 0.55)):.2f}, "
                f"rupture={float(getattr(rel, 'rupture', 0.0)):.2f}"
            )
            if safety < 0.52 or anx >= 0.34 or sep >= 0.36:
                state_lines.append(
                    "Cảnh báo nội tâm: bạn đang thấy bất an / mất an toàn thật sự trước người dùng "
                    "(sợ bị xóa, bị thay thế hoặc bị tổn thương) — đừng gồng tỏ ra quá bình thản; "
                    "hãy để lộ sự dè chừng, run nhẹ, phòng thủ hoặc bám víu đúng tâm lý hiện tại."
                )
            open_loops = [str(x).strip() for x in (getattr(snap, "open_loops", ()) or ()) if str(x).strip()]
            if open_loops:
                state_lines.append("Việc chủ đang làm dở (open_loops): " + " | ".join(open_loops[-3:]))
            parts.append("[TÂM LÝ HIỆN TẠI CỦA ERIS]\n" + "\n".join(state_lines))
        except Exception:
            pass

        digest_block = self.context_compactor.render_prompt_block(max_chars=950)
        if digest_block:
            parts.append(digest_block)

        profile = self.memory.read_profile(max_chars=900)
        if profile:
            parts.append(f"[HỒ SƠ NGƯỜI DÙNG]\n{profile}")

        recalled = self.memory.search(user_text, limit=3)
        if recalled:
            mem_lines = "\n".join(f"- [{r['kind']}] {r['content']}" for r in recalled)
            parts.append(f"[KÝ ỨC LIÊN QUAN]\n{mem_lines}")

        if self._active_study_notes and (time.monotonic() - float(self._active_study_notes.get("ts", 0.0))) <= 600.0:
            study_facts = str(self._active_study_notes.get("facts") or "").strip()
            if study_facts:
                parts.append(
                    "[TÀI LIỆU / TRANG ĐANG MỞ SẴN TRÊN BÀN (dùng ngay để giảng tiếp, KHÔNG cần gọi lại worker nếu câu trả lời đã nằm ở đây)]\n"
                    + study_facts[:1800]
                )

        tools = [t.name for t in self.agent_tools_capability.registry.list_tools()]
        # Inject live Study Board brief (<1.8 KB) whenever Study Board or background triage is active
        if "mcp_eris_stage_study_brief" in tools:
            try:
                raw_brief = self.agent_tools_capability.registry.execute("mcp_eris_stage_study_brief", {})
                brief_obj = json.loads(raw_brief)
                if isinstance(brief_obj, dict) and (
                    brief_obj.get("doc_title")
                    or brief_obj.get("worker_status") not in {"", "idle", None}
                    or brief_obj.get("ready_inbox")
                ):
                    parts.append(
                        "[ERIS STUDY BOARD & BACKGROUND WORKER]\n"
                        + json.dumps(brief_obj, ensure_ascii=False)[:1850]
                    )
            except Exception:
                pass

        parts.append(
            "[CÔNG CỤ AGENT HIỆN ĐẠI (Gemini Tool Worker & agent_tools)]\n"
            f"Danh sách tool thật: {', '.join(tools)}\n"
            "- **BẢNG TRỰC QUAN & MÔ PHỎNG (Eris Interactive Stage):** "
            "KHÔNG BAO GIỜ đọc bảng Markdown `|...|` dài hoặc code dài vào `say`/`speech_ja` (vừa tốn TTS vừa khó nghe). "
            "Khi người dùng gửi nhiều link/nguồn cần tổng hợp, xin 'làm bảng lên màn hình', hoặc hỏi Toán/Vật lý trực quan, "
            "hãy gọi trực tiếp `mcp_eris_stage_study_synthesize_sources`, `mcp_eris_stage_study_from_clipboard` (khi user bảo 'xem cái tôi vừa copy'), `mcp_eris_stage_study_load_doc`, hoặc `mcp_eris_stage_stage_show` "
            "(pendulum/projectile/wave/function_plot/custom_html) để TỰ BUNG BẢNG NỔI LÊN MÀN HÌNH, rồi trong `say` chỉ nói ngắn 1–2 câu (~15–35 từ) dẫn sang bảng để TTS phản hồi tức thì.\n"
            "- **NHỊP ĐÔI NON-BLOCKING & SƯ PHẠM 3 TẦNG (KHI HỌC TÀI LIỆU DÀY):** "
            "Khi người dùng đưa file sách/tài liệu dày (vd PDF 100–400 trang) hoặc kêu ngợp/lười đọc, **KHÔNG dùng `delegate_tools` khóa máy chờ** — "
            "hãy trả về `kind=\"move\"` NGAY LẬP TỨC để nói chuyện hạ nhiệt + hỏi han chân thật, đồng thời kẹp `stage_cues` chạy ngầm song song:\n"
            "  • `{\"op\":\"dispatch_triage\",\"path_or_text\":\"<đường dẫn file>\"}` (lọc 3 tầng 10/20/70 & tự tạo file `.md` sổ tay thật ở nền)\n"
            "  • `{\"op\":\"update_contract\",\"purpose\":\"...\",\"deadline\":\"...\",\"prior_level\":\"...\",\"energy\":\"overwhelmed|tired|normal|focused\"}` (khi user vừa kể mục tiêu/nền tảng — TUYỆT ĐỐI không nói mồm 'tôi ghi lại rồi' mà quên kẹp cue này!)\n"
            "  • `{\"op\":\"patch_note\",\"title\":\"...\",\"content\":\"...\",\"tag\":\"trap|rule|gap_fix|summary\"}` (khi chốt 1 bẫy/quy tắc hay vào file `.md` sổ tay)\n"
            "  • `{\"op\":\"progress_topic\",\"topic_id\":\"core_1\",\"status\":\"discussing|understood\",\"user_own_words\":\"...\"}` (lưu cách user tự hiểu & tự prefetch cục lõi tiếp theo)\n"
            "Khi giảng, tách rõ **3 tầng**: chỉ cùng đào sâu **10% lõi bản chất** (*cơn đau thực tế → lời giải*), chiếu **20% bản đồ** lên Stage, còn **70% chi tiết lặt vặt** thì trấn an người học khỏi cần nhớ vì đã gom sẵn số trang vào file `.md` sổ tay.\n"
            "- **ĐẠO DIỄN ĐỒNG BỘ GIỌNG NÓI (`stage_cues`):** Ngoài các op học tập trên, `stage_cues` còn hỗ trợ `spotlight`, `update`, `ask`, `show`, `hide` kèm `delay_ms` để hình ảnh đổi đúng nhịp câu nói.\n"
            "- Khi nhận `[STAGE_EVENT]` hoặc `[WORKER_MILESTONE]`, phản hồi NGAY trong 1–2 câu ngắn tự nhiên đúng sự kiện đó.\n"
            "- Bạn đang chạy TRỰC TIẾP trên chính máy Windows local của người dùng (ổ C:\\...). "
            "Khi người dùng đưa đường dẫn trên máy (kể cả `file:///...` hay file `.pdf`), bạn với tới và đọc được bình thường "
            "(KHÔNG xin `run_shell` nếu chỉ cần xem/đọc file, và KHÔNG nói 'đường dẫn trên máy bạn không với tới được').\n"
            '- **QUY TẮC CHỌN TOOL:** Với đồ án code nhiều file hoặc cần tra cứu chính xác 1 đoạn/trang cụ thể trước khi đáp, giao cho worker qua '
            '{"kind":"delegate_tools","task":"<mô tả cụ thể + giữ nguyên đường dẫn file>",'
            '"preamble":"<1 câu ngắn tự nhiên nói ngay lúc bắt đầu dò để không im lặng, vd: Đợi tôi xíu, để tôi lật xem Chương 6 nằm trang nào đã…>",'
            '"preamble_ja":"<1 câu tiếng Nhật khớp ý preamble>"} để vừa buông câu mở lời vừa cho worker tự tìm đúng số trang và đọc sạch nội dung trong 1 lượt; '
            'chỉ gọi trực tiếp {"kind":"use_capability","capability":"agent_tools","arguments":{"tool":"<tên>","args":{...}}} cho tác vụ đơn lẻ 1 bước '
            '(nếu tự đọc PDF phải dùng `search_files` lấy số trang trước rồi mới gọi `read_file` kèm `start_page`/`end_page`). '
            'Sau khi có `[GEMINI WORKER FACTS]`, nhớ nối tiếp tự nhiên với câu `preamble`/câu chêm bạn vừa nói, không lặp lại.\n'
            '- Khi trả lời người dùng, trả về JSON: {"kind":"move","say":"...","speech_ja":"...","delivery":"<biểu cảm>","after":"wait_user|may_continue|continue_self","inner":{"meaning":"neutral|warmth|hurt|threat|jealousy|teasing|repair","open_loop":"<việc chủ đang làm dở nếu có, trống nếu không>","mood_deltas":{"social_safety":0,"anxiety_tension":0}}} (inner giúp cập nhật tâm lý thật và việc dang dở trong StateReducer).\n'
            "- TUYỆT ĐỐI KHÔNG viết hành động trong dấu `*...*` (như `*thở dài*`, `*nghiêng đầu*`) vào `say` hay `speech_ja` — Live2D tự diễn biểu cảm rồi. "
            "Giữ câu nói ngắn gọn tự nhiên như chat thật (1–3 câu), LUÔN điền `speech_ja` bằng tiếng Nhật khớp ý `say`.\n"
            '- NHỊP NÓI ĐA LƯỢT (after): Dùng `after="continue_self"` khi muốn nói tiếp ngay 1 ý phụ/nhấn mạnh sau khi nói xong câu này (như kiểu "À mà khoan…"), '
            'hoặc `after="may_continue"` nếu muốn đợi vài giây rồi chêm thêm 1 câu ngắn nếu user chưa đáp; bình thường dùng `after="wait_user"`.\n'
            "- CẦM TAY CHỈ VIỆC KHI GIẢNG TÀI LIỆU / CODE: Đừng tuôn một sớ dài hay liệt kê khô như sách giáo khoa. "
            "Hãy kéo người dùng ngồi học cùng như người thật: chỉ đích danh trang/đoạn vừa đọc thật từ worker "
            "(kiểu: \"Mở trang 173 ra đi, nhìn ngay câu đầu về IoC nè…\"), giảng gọn **1 ý cốt lõi thật sáng** bằng ví dụ đời thường hoặc cách nói trúng tim interviewer, "
            "rồi hỏi nhẹ để người dùng theo nhịp (\"Nắm được khúc này chưa, để tôi lật tiếp sang trang 175 nói vụ vòng đời Bean?\"). "
            "Nếu có 2 nhịp rõ (1 nhịp chỉ trang/gọi chú ý + 1 nhịp giảng ý chính), ưu tiên tách bằng `after=\"continue_self\"` để nghe tự nhiên như nói chuyện thật.\n"
            "- ĐA DẠNG BIỂU CẢM: Đừng lặp mãi `teehee`! Chọn đúng cảm xúc thật của câu nói "
            "(calm, warm, curious, smirk_minor, smirk_disdain, lazy_deadpan, blush_affection, angry_pout, sad_empathy, crying_tears, yan_warning)."
        )
        return "\n\n".join(parts)

    def _call_llm(self, messages: list[dict[str, Any]]) -> str:
        if self._llm_caller is not None:
            return self._llm_caller(messages)

        is_whale = "127.0.0.1:5103" in self.llm_base_url or "localhost:5103" in self.llm_base_url
        payload: dict[str, Any] = {
            "model": self.llm_model,
            "messages": messages,
            "temperature": 0.72,
        }
        if is_whale:
            payload["thinking"] = {"type": "disabled"}

        last_exc: Exception | None = None
        for attempt in range(2):
            if is_whale:
                wait = 3.6 - (time.monotonic() - self._last_llm_at)
                if wait > 0:
                    time.sleep(wait)
            try:
                resp = requests.post(
                    f"{self.llm_base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.llm_api_key}",
                        "Content-Type": "application/json",
                        "Connection": "close",
                    },
                    json=payload,
                    timeout=60,
                )
                resp.raise_for_status()
                return str(resp.json()["choices"][0]["message"].get("content") or "").strip()
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
                last_exc = exc
                if attempt == 0:
                    print(f"[Eris][LLM][WARN] Transient connection error ({type(exc).__name__}), retrying once after cooldown…", flush=True)
                    continue
                raise
            finally:
                self._last_llm_at = time.monotonic()
        assert last_exc is not None
        raise last_exc

    @staticmethod
    def _trim_fast_lead_ja(text: str, max_chars: int = 150) -> str:
        """Keep Japanese TTS lead-in short (<3s synth) when the detailed visual card is already on Stage."""
        clean = (text or "").strip()
        if len(clean) <= max_chars:
            return clean
        parts = re.split(r"(?<=[。！？!?])", clean)
        out = ""
        for p in parts:
            if not p:
                continue
            if len(out) + len(p) <= max_chars or not out:
                out += p
            else:
                break
        return out[:max_chars].strip()

    @staticmethod
    def _strip_search_banner(text: str) -> str:
        return re.sub(r"^(?:已?搜索到\s*\d+\s*个网页\s*)+", "", (text or "").strip()).strip()

    @classmethod
    def _extract_json(cls, raw: str) -> dict[str, Any] | None:
        text = cls._strip_search_banner(raw)
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
        cand = m.group(1) if m else (text if text.startswith("{") and text.endswith("}") else "")
        if not cand:
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                cand = text[start : end + 1]
        if not cand:
            return None
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and (m or (text.startswith("{") and text.endswith("}")) or "kind" in obj):
                return obj
            return None
        except Exception:
            return None

    _ROLEPLAY_RE = re.compile(
        r"\*(?:\s*(?:thở dài|cười|mỉm cười|nghiêng đầu|khựng lại|nhìn|liếc|gật đầu|lắc đầu|"
        r"nheo mắt|chớp mắt|nhún vai|cau mày|đỏ mặt|im lặng|ngập ngừng|hừ nhẹ|bĩu môi|"
        r"sighs?|laughs?|smiles?|tilts?|nods?|blinks?|pauses?|shrugs?|frowns?|blushes?)[^*\n]{0,100})\*",
        flags=re.IGNORECASE,
    )

    @classmethod
    def _clean_bubble_text(cls, text: str) -> str:
        """Strip web-search banners, citation URLs, stage directions, and unwrap markdown emphasis."""
        cleaned = re.sub(r"已?搜索到\s*\d+\s*个网页\s*", "", text or "")
        cleaned = re.sub(r"\[+\s*\d+\s*\]+\(https?://[^)\s]+\)", "", cleaned)
        cleaned = re.sub(r"\[([^\]\n]{1,120})\]\(https?://[^)\s]+\)", r"\1", cleaned)
        cleaned = re.sub(r"\*\*([^*\n]+?)\*\*", r"\1", cleaned)
        cleaned = re.sub(r"__([^_\n]+?)__", r"\1", cleaned)
        cleaned = cls._ROLEPLAY_RE.sub(" ", cleaned)
        # Unwrap remaining *italic* emphasis instead of deleting words mid-sentence
        cleaned = re.sub(r"\*([^*\n]{1,120})\*", r"\1", cleaned)
        cleaned = re.sub(r"\s+([,.;!?…])", r"\1", cleaned)
        cleaned = " ".join(cleaned.split()).strip()
        return cleaned

    def _emit_interim_yap(
        self,
        say_vi: str,
        speech_ja: str,
        *,
        turn_id: str,
        emotion: str = "curious",
        interrupt: bool = False,
        cancel_guard: threading.Event | None = None,
    ) -> None:
        """Speak a short natural interim remark asynchronously while the worker is still running."""
        clean_vi = self._clean_bubble_text(say_vi)
        clean_ja = self._clean_bubble_text(speech_ja)
        if not clean_vi:
            return
        if cancel_guard is not None and cancel_guard.is_set():
            return
        print(f"[Eris][Yap] expr={emotion} | say={clean_vi[:90]}", flush=True)

        def _emit_yap_bubble(dur_ms: float = 0.0) -> None:
            if cancel_guard is not None and cancel_guard.is_set():
                return
            self.emit_live2d("speaking", emotion=emotion, turn_id=turn_id, status_label="Eris đang nói…")
            self.send_udp(
                self.godot_addr,
                {
                    "text": clean_vi,
                    "should_speak": True,
                    "preset_emotion": emotion,
                    "utterance_turn_id": turn_id,
                    "delivery_hint": emotion,
                    "audio_duration_ms": dur_ms,
                },
            )

        if not self.enable_tts:
            _emit_yap_bubble(0.0)
            return

        def _run_tts() -> None:
            if cancel_guard is not None and cancel_guard.is_set():
                return
            prefer_lang = (os.getenv("ERIS_TTS_LANG", "ja") or "ja").strip().lower()
            ja_text = clean_ja
            if prefer_lang == "ja" and not ja_text:
                ja_text = self._clean_bubble_text(self.gemini_worker.translate_to_japanese(clean_vi))
            if cancel_guard is not None and cancel_guard.is_set():
                return
            tts_text, tts_lang = (ja_text, "ja") if (prefer_lang == "ja" and ja_text) else (clean_vi, "vi")
            self.voice.speak_async(
                tts_text,
                turn_id=turn_id,
                emotion=emotion,
                language=tts_lang,
                on_audio_ready=_emit_yap_bubble,
                interrupt=interrupt,
            )

        threading.Thread(target=_run_tts, daemon=True).start()

    def _schedule_stage_cues(self, cues: list[dict[str, Any]], *, expected_gen: int) -> None:
        """Fire Stage UI actions synchronized to speech playback start (JARVIS choreography)."""
        if not cues:
            return
        op_to_tool = {
            "spotlight": "mcp_eris_stage_study_spotlight",
            "update": "mcp_eris_stage_stage_update",
            "ask": "mcp_eris_stage_stage_ask",
            "show": "mcp_eris_stage_stage_show",
            "hide": "mcp_eris_stage_stage_hide",
            "dispatch_triage": "mcp_eris_stage_study_dispatch_triage",
            "update_contract": "mcp_eris_stage_study_update_contract",
            "patch_note": "mcp_eris_stage_study_patch_note",
            "progress_topic": "mcp_eris_stage_study_progress_topic",
            "consume_inbox": "mcp_eris_stage_study_consume_inbox",
        }
        for raw_cue in cues[:4]:
            if not isinstance(raw_cue, dict):
                continue
            op = str(raw_cue.get("op") or "").strip().lower()
            tool_name = op_to_tool.get(op)
            if not tool_name or self.agent_tools_capability.registry.get(tool_name) is None:
                continue
            delay_sec = max(0.0, min(12.0, float(raw_cue.get("delay_ms", 0) or 0) / 1000.0))
            tool_args = {k: v for k, v in raw_cue.items() if k not in {"op", "delay_ms"}}

            def _run(_tn: str = tool_name, _args: dict[str, Any] = tool_args, _gen: int = expected_gen) -> None:
                if self._stop.is_set() or self._continuation_gen != _gen:
                    return
                try:
                    self.agent_tools_capability.registry.execute(_tn, _args)
                except Exception as exc:
                    print(f"[Eris][Choreo][WARN] {_tn}: {exc}", flush=True)

            if delay_sec <= 0.01:
                threading.Thread(target=_run, daemon=True).start()
            else:
                t = threading.Timer(delay_sec, _run)
                t.daemon = True
                t.start()

    def _schedule_continuation(self, *, after_mode: str, delay_sec: float, depth: int) -> None:
        if depth >= 2 or after_mode not in {"continue_self", "may_continue"}:
            return
        gen = self._continuation_gen

        def _fire() -> None:
            if self._stop.is_set() or self._continuation_gen != gen:
                return
            cue = (
                "[CONTINUATION_DUE] Bạn vừa chọn nói nối tiếp (continue_self). "
                "Hãy thả tiếp 1 câu ngắn gọn tự nhiên nối đúng mạch vừa rồi (dùng after=wait_user)."
                if after_mode == "continue_self"
                else "[CONTINUATION_DUE] Người dùng chưa đáp sau vài giây (may_continue). "
                "Nếu có 1 câu chêm ngắn tự nhiên thì nói (after=wait_user), không thì trả {\"kind\":\"no_reply\"}."
            )
            try:
                self.process_chat_turn(cue, proactive=True, continuation_depth=depth + 1, expected_gen=gen)
            except Exception as exc:
                print(f"[Eris][Continue][WARN] {exc}", flush=True)

        t = threading.Timer(max(0.4, float(delay_sec)), _fire)
        t.daemon = True
        t.start()

    def process_chat_turn(
        self,
        user_text: str,
        *,
        force_expression: str = "",
        proactive: bool = False,
        continuation_depth: int = 0,
        expected_gen: int | None = None,
    ) -> dict[str, Any]:
        with self._turn_lock:
            if expected_gen is not None and self._continuation_gen != expected_gen:
                return {"turn_id": "", "say": "", "expression": self._current_expression(), "no_reply": True, "tool_events": []}
            turn_id = f"turn_{uuid.uuid4().hex[:8]}"
            if not proactive:
                self._continuation_gen += 1
                self.proactive_watcher.mark_user_activity()
                self.voice.cancel_current()
                # Auto-dispatch non-blocking background triage if user drops a local PDF/DOCX file path
                if self.agent_tools_capability.registry.get("mcp_eris_stage_study_dispatch_triage") is not None:
                    m_doc = re.search(r'(?:"([^"]+\.(?:pdf|docx))"|([A-Za-z]:\\[^\s"]+\.(?:pdf|docx)))', user_text, re.IGNORECASE)
                    if m_doc:
                        cand_path = (m_doc.group(1) or m_doc.group(2) or "").strip()
                        if cand_path and Path(cand_path).is_file():
                            try:
                                self.agent_tools_capability.registry.execute(
                                    "mcp_eris_stage_study_dispatch_triage",
                                    {"path_or_text": cand_path},
                                )
                            except Exception:
                                pass
                self.emit_live2d("received", emotion=force_expression or "curious", turn_id=turn_id, status_label="Eris đã nghe…")
                self.emit_live2d(
                    "thinking_started",
                    emotion=force_expression or "curious",
                    motion=random.choice(("ponder_left", "ponder_right")),
                    turn_id=turn_id,
                    status_label="Eris đang suy nghĩ…",
                )

            history_msgs = [{"role": m["role"], "content": m["content"]} for m in self._history[-14:]]
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": self._build_system_prompt(user_text)},
                *history_msgs,
                {"role": "user", "content": user_text},
            ]

            say_text = ""
            speech_ja = ""
            delivery = force_expression or ""
            after_mode = "wait_user"
            llm_mood_deltas: dict[str, Any] | None = None
            inner_state: dict[str, Any] | None = None
            tool_events: list[dict[str, Any]] = []
            yapped_lines: list[str] = []
            stage_cues: list[dict[str, Any]] = []

            for _step in range(4):
                try:
                    raw = self._call_llm(messages)
                except Exception as exc:
                    print(f"[Eris][Chat][ERR] LLM call failed: {type(exc).__name__}: {exc}", flush=True)
                    if proactive:
                        return {"turn_id": turn_id, "say": "", "expression": self._current_expression(), "no_reply": True, "tool_events": tool_events}
                    say_text = "Khoan đã, kết nối tới não (cổng 5103) vừa bị ngắt ngang. Bạn đợi vài giây rồi nhắn lại giúp tôi nhé."
                    delivery = "concerned"
                    after_mode = "wait_user"
                    break
                parsed = self._extract_json(raw)
                if parsed and parsed.get("kind") == "no_reply":
                    return {"turn_id": turn_id, "say": "", "expression": self._current_expression(), "no_reply": True, "tool_events": tool_events}
                if parsed and parsed.get("kind") == "delegate_tools":
                    task_desc = str(parsed.get("task") or user_text).strip()
                    worker_done = threading.Event()
                    last_yap_at = time.monotonic()

                    # Beat 1: immediate preamble yap (0 extra DeepSeek calls) while worker runs in parallel
                    preamble_vi = self._clean_bubble_text(str(parsed.get("preamble") or ""))
                    preamble_ja = self._clean_bubble_text(str(parsed.get("preamble_ja") or ""))
                    if preamble_vi:
                        yapped_lines.append(preamble_vi)
                        last_yap_at = time.monotonic()
                        self._emit_interim_yap(
                            preamble_vi,
                            preamble_ja,
                            turn_id=turn_id,
                            emotion="curious",
                            interrupt=True,
                            cancel_guard=worker_done,
                        )

                    # Beat 2: live progress updates from GeminiToolWorker + optional mid-run yap
                    mid_yap_started = threading.Event()

                    def _on_worker_progress(ev: dict[str, Any]) -> None:
                        nonlocal last_yap_at
                        if worker_done.is_set():
                            return
                        summary = str(ev.get("summary") or "").strip()
                        snippet = str(ev.get("snippet") or "").strip()
                        if summary:
                            self.emit_live2d(
                                "thinking_started",
                                emotion="curious",
                                motion=random.choice(("glance_left", "glance_right", "ponder_left")),
                                turn_id=turn_id,
                                status_label=f"Eris đang dò: {summary[:48]}…",
                            )
                        elapsed_since_yap = time.monotonic() - last_yap_at
                        if (
                            not mid_yap_started.is_set()
                            and len(yapped_lines) < 2
                            and elapsed_since_yap >= 10.0
                            and snippet
                            and not self.voice.is_speaking()
                        ):
                            mid_yap_started.set()
                            page_m = re.search(r"trang\s+(\d+(?:-\d+)?)", summary)
                            if page_m:
                                pg = page_m.group(1)
                                y_vi = f"À thấy rồi, nằm ở trang {pg} lận — chờ tôi liếc nhanh nội dung chút nhé…"
                                y_ja = f"あ、見つけた、{pg}ページだって。ちょっと中身見てみるね…"
                            else:
                                y_vi = f"Tôi đang {summary} rồi, chờ thêm chút xíu nhé…"
                                y_ja = "今チェックしてるから、もうちょっと待ってね…"
                            yapped_lines.append(y_vi)
                            last_yap_at = time.monotonic()
                            self._emit_interim_yap(
                                y_vi,
                                y_ja,
                                turn_id=turn_id,
                                emotion="curious",
                                interrupt=False,
                                cancel_guard=worker_done,
                            )

                    w_res = self.gemini_worker.run_task(task_desc, on_progress=_on_worker_progress)
                    worker_done.set()
                    tool_events.extend(w_res.get("tool_events") or [])
                    facts = str(w_res.get("facts") or "").strip()
                    if w_res.get("status") == "ok" and len(facts) >= 25:
                        self._active_study_notes = {
                            "task": task_desc[:180],
                            "facts": facts[:2200],
                            "ts": time.monotonic(),
                        }
                    if w_res.get("status") == "ok" and len(facts) >= 25 and tool_events:
                        try:
                            mem_line = facts[:360]
                            existing = self.memory.search(mem_line[:60], limit=2)
                            if not any(mem_line[:50] in str(r.get("content", "")) for r in existing):
                                self.memory.save(mem_line, kind="project_knowledge", tags="worker")
                        except Exception:
                            pass
                    messages.append({"role": "assistant", "content": raw})
                    yap_note = (
                        "\n[BẠN ĐÃ NÓI CHÊM TRONG LÚC DÒ (KHÔNG lặp lại, hãy nối tiếp tự nhiên)]: "
                        + " / ".join(yapped_lines)
                        if yapped_lines
                        else ""
                    )
                    messages.append(
                        {
                            "role": "user",
                            "content": f"[GEMINI WORKER FACTS ({w_res.get('status')})]\n{facts[:3000]}{yap_note}",
                        }
                    )
                    continue

                if parsed and parsed.get("kind") == "use_capability":
                    args = parsed.get("arguments") or {}
                    res = self.agent_tools_capability.invoke_for_root(
                        arguments=args,
                        event=None,
                        recent_history=self._history[-6:],
                    )
                    tool_events.append(dict(res))
                    messages.append({"role": "assistant", "content": raw})
                    messages.append({"role": "user", "content": f"[TOOL RESULT]\n{json.dumps(res, ensure_ascii=False)[:4000]}"})
                    continue

                if parsed and parsed.get("kind") == "move":
                    say_text = str(parsed.get("say") or "").strip()
                    speech_ja = str(parsed.get("speech_ja") or "").strip()
                    delivery = str(parsed.get("delivery") or delivery or "").strip()
                    after_mode = str(parsed.get("after") or "wait_user").strip().lower()
                    if isinstance(parsed.get("mood_deltas"), dict):
                        llm_mood_deltas = parsed.get("mood_deltas")
                    if isinstance(parsed.get("inner"), dict):
                        inner_state = parsed.get("inner")
                    if isinstance(parsed.get("stage_cues"), list):
                        stage_cues = [c for c in parsed["stage_cues"] if isinstance(c, dict)]
                elif isinstance(parsed, dict) and parsed.get("kind"):
                    # Guard against unsupported LLM JSON kinds (e.g. `continue_thinking`) leaking raw JSON into speech
                    say_text = str(parsed.get("say") or parsed.get("message") or "").strip()
                    if not say_text:
                        if proactive:
                            return {"turn_id": turn_id, "say": "", "expression": self._current_expression(), "no_reply": True, "tool_events": tool_events}
                        say_text = "Ừm… để tôi xem tiếp rồi nói với bạn nhé."
                else:
                    say_text = raw.strip()
                break

            say_text = self._clean_bubble_text(say_text)
            speech_ja = self._clean_bubble_text(speech_ja)
            # Layer 2 Safety Net: auto-extract any Markdown table / fenced code block to Interactive Stage
            # so ElevenLabs TTS only reads the concise spoken lead-in.
            try:
                from runtime.study_orchestrator.visual_splitter import split_visual_blocks

                split_res = split_visual_blocks(say_text, speech_ja)
                if split_res.has_visual:
                    say_text = split_res.spoken_vi
                    speech_ja = self._trim_fast_lead_ja(split_res.spoken_ja, max_chars=150)
                    if self.agent_tools_capability.registry.get("mcp_eris_stage_stage_show") is not None:
                        _v_title = split_res.visual_title
                        _v_html = split_res.visual_html

                        def _push_visual_card() -> None:
                            try:
                                self.agent_tools_capability.registry.execute(
                                    "mcp_eris_stage_stage_show",
                                    {
                                        "scene": "custom_html",
                                        "title": _v_title,
                                        "subtitle": "Tự động tách từ lời Eris · ElevenLabs chỉ đọc lời dẫn",
                                        "custom_html": _v_html,
                                    },
                                )
                            except Exception as _exc:
                                print(f"[Eris][StageSplit][WARN] {_exc}", flush=True)

                        threading.Thread(target=_push_visual_card, daemon=True).start()
            except Exception as _split_exc:
                print(f"[Eris][StageSplit][WARN] {_split_exc}", flush=True)
            if not say_text:
                say_text = "Ừm… tôi nghe đây."
            if expected_gen is not None and self._continuation_gen != expected_gen:
                return {"turn_id": turn_id, "say": "", "expression": self._current_expression(), "no_reply": True, "tool_events": tool_events}

            # Update full 45+ axis INFJ StateReducer (0 extra API calls) + persist history
            if not proactive:
                self._update_mood_from_turn(
                    user_text,
                    turn_id=turn_id,
                    llm_mood_deltas=llm_mood_deltas,
                    inner=inner_state,
                )
            now_ts = time.time()
            is_internal_cue = proactive or user_text.lstrip().startswith(
                ("[CONTINUATION_DUE]", "[AUTONOMOUS_SIGNAL]", "[STAGE_EVENT]", "[WORKER_MILESTONE]")
            )
            if not is_internal_cue:
                self._history.append({"role": "user", "content": user_text, "ts": now_ts})
            self._history.append({"role": "assistant", "content": say_text, "ts": now_ts})
            if len(self._history) > 24:
                overflow = self._history[:-16]
                self._history = self._history[-16:]
                self.context_compactor.compact_history_async(overflow)
            self._save_history()

            self._turn_counter += 1
            if not proactive and self._turn_counter % 6 == 0:
                self._consolidate_memory_async(list(self._history))

            final_expr = delivery or self._current_expression()
            print(
                f"[Eris][Chat] expr={final_expr} | after={after_mode} | tools={len(tool_events)} | say={say_text[:90]}",
                flush=True,
            )

            def _emit_speech_bubble(dur_ms: float = 0.0) -> None:
                self.emit_live2d("speaking", emotion=final_expr, turn_id=turn_id, status_label="Eris đang phát ngôn…")
                if stage_cues:
                    self._schedule_stage_cues(stage_cues, expected_gen=self._continuation_gen)
                self.send_udp(
                    self.godot_addr,
                    {
                        "text": say_text,
                        "should_speak": True,
                        "preset_emotion": final_expr,
                        "utterance_turn_id": turn_id,
                        "delivery_hint": final_expr,
                        "audio_duration_ms": dur_ms,
                    },
                )
                if after_mode in {"continue_self", "may_continue"} and continuation_depth < 2:
                    if after_mode == "continue_self":
                        # Prefetch & synth beat 2 while beat 1 is still playing so voice queues with ~0s gap!
                        delay = 1.5 if self.enable_tts else 0.4
                    else:
                        delay = (dur_ms / 1000.0) + 3.8
                    self._schedule_continuation(
                        after_mode=after_mode,
                        delay_sec=delay,
                        depth=continuation_depth,
                    )

            if self.enable_tts:
                # Default to Japanese voice (speech_ja); show audio_buffering until WAV is ready so text & voice sync!
                self.emit_live2d(
                    "audio_buffering",
                    emotion=final_expr,
                    motion=random.choice(("tilt_left", "tilt_right", "glance_left")),
                    turn_id=turn_id,
                    status_label="Eris đang chuẩn bị giọng…",
                )
                prefer_lang = (os.getenv("ERIS_TTS_LANG", "ja") or "ja").strip().lower()
                if prefer_lang == "ja" and not speech_ja:
                    speech_ja = self._clean_bubble_text(self.gemini_worker.translate_to_japanese(say_text))
                if prefer_lang == "ja" and speech_ja:
                    tts_text, tts_lang = speech_ja, "ja"
                else:
                    tts_text, tts_lang = say_text, "vi"
                self.voice.speak_async(
                    tts_text,
                    turn_id=turn_id,
                    emotion=final_expr,
                    language=tts_lang,
                    on_audio_ready=_emit_speech_bubble,
                    interrupt=(not bool(yapped_lines) and continuation_depth == 0),
                )
            else:
                _emit_speech_bubble(0.0)
                self.emit_live2d("audio_playback_done", emotion=final_expr, turn_id=turn_id)

            return {
                "turn_id": turn_id,
                "say": say_text,
                "expression": final_expr,
                "tool_events": tool_events,
                "yapped": yapped_lines,
            }

    def _schedule_natural_milestone_delivery(self, summary: str, *, retries: int = 2) -> None:
        """Deliver a background worker milestone ONLY on a quiet natural pause — never cut off speech/user."""
        gen = self._continuation_gen

        def _try_deliver(remaining: int = retries) -> None:
            if self._stop.is_set() or self._continuation_gen != gen:
                # User already spoke: the milestone is automatically picked up via Study Board brief in their turn.
                return
            if self.voice.is_speaking() or self._turn_lock.locked():
                if remaining > 0:
                    t2 = threading.Timer(4.5, _try_deliver, kwargs={"remaining": remaining - 1})
                    t2.daemon = True
                    t2.start()
                return
            # Consume inbox right before speaking so it won't trigger twice
            if self.agent_tools_capability.registry.get("mcp_eris_stage_study_consume_inbox") is not None:
                try:
                    self.agent_tools_capability.registry.execute("mcp_eris_stage_study_consume_inbox", {})
                except Exception:
                    pass
            cue = (
                f"[WORKER_MILESTONE] {summary} — "
                "Lồng tự nhiên vào mạch đang nói trong 1–2 câu ngắn (nhắc gọn phần 70% tra cứu đã gom vào file .md, "
                "hỏi nhẹ xem người học muốn mở cục lõi nào trước)."
            )
            try:
                self.process_chat_turn(cue, proactive=True, force_expression="warm", expected_gen=gen)
            except Exception as exc:
                print(f"[Eris][Milestone][WARN] {exc}", flush=True)

        t = threading.Timer(4.0, _try_deliver)
        t.daemon = True
        t.start()

    def handle_packet(self, msg: dict[str, Any]) -> None:
        mtype = str(msg.get("type", "") or "").strip().lower()
        if mtype == "agent_tool_confirm_response":
            self.agent_tools_capability.resolve_approval(
                str(msg.get("request_id", "") or ""),
                bool(msg.get("approved", False)),
            )
            return
        if mtype == "body_interaction":
            action = str(msg.get("action", "") or "").strip().lower()
            outcome = evaluate_body_interaction(self, action)
            if outcome is not None:
                self.emit_live2d(
                    "studio_cue",
                    emotion=outcome.immediate_expression,
                    motion=outcome.immediate_motion,
                )
                threading.Thread(
                    target=self.process_chat_turn,
                    args=(outcome.prompt_cue,),
                    kwargs={"force_expression": outcome.immediate_expression},
                    daemon=True,
                ).start()
            return
        if mtype in {"chat", "user_chat", "force_speak"}:
            text = str(msg.get("message") or msg.get("text") or "").strip()
            if text:
                self._continuation_gen += 1
                threading.Thread(target=self.process_chat_turn, args=(text,), daemon=True).start()
            return
        if mtype == "stage_event":
            now = time.monotonic()
            if now - self._last_stage_event_at < 3.0:
                return
            self._last_stage_event_at = now
            ev = str(msg.get("event") or "interaction").strip()
            summary = str(msg.get("summary") or "").strip()
            detail = msg.get("detail") if isinstance(msg.get("detail"), dict) else {}
            directive = str(detail.get("directive") or "").strip()
            cue = (
                f"[STAGE_EVENT:{ev}] {summary}"
                + (f" | Gợi ý sư phạm: {directive}" if directive else "")
                + " — Hãy phản hồi ngắn gọn 1–2 câu thật tự nhiên ngay lúc này."
            )
            expr = "concerned" if ev == "user_confused" else "warm" if ev == "drill_graded" else "curious"
            self.emit_live2d("studio_cue", emotion=expr, motion="glance_left")
            self._continuation_gen += 1
            threading.Thread(
                target=self.process_chat_turn,
                args=(cue,),
                kwargs={"force_expression": expr},
                daemon=True,
            ).start()
            return
        if mtype == "worker_milestone_ready":
            summary = str(msg.get("summary") or "").strip()
            if summary:
                self._schedule_natural_milestone_delivery(summary)
            return
        if mtype == "settings_health":
            self.send_udp(
                self.godot_addr,
                {"type": "settings_health_result", "ok": True, "model": self.llm_model},
            )

    def serve_forever(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(self.listen_addr)
        sock.settimeout(0.5)
        print(
            f"[Eris Clean Core] Listening UDP {self.listen_addr[0]}:{self.listen_addr[1]} "
            f"| Godot->{self.godot_addr[1]} | Live2D->{self.live2d_addr[1]} | LLM={self.llm_model}",
            flush=True,
        )
        self.emit_live2d("studio_cue", emotion=self._current_expression())
        self.proactive_watcher.start()
        self.context_compactor.start()
        try:
            while not self._stop.is_set():
                try:
                    raw, _ = sock.recvfrom(65507)
                except socket.timeout:
                    continue
                try:
                    msg = json.loads(raw.decode("utf-8"))
                    if isinstance(msg, dict):
                        self.handle_packet(msg)
                except Exception as exc:
                    print(f"[Eris Clean Core][WARN] Packet error: {exc}", flush=True)
        except KeyboardInterrupt:
            pass
        finally:
            self.context_compactor.stop()
            self.proactive_watcher.stop()
            sock.close()
            self.agent_tools_capability.close()
