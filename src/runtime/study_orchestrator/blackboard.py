# -*- coding: utf-8 -*-
"""Shared Blackboard for Eris Study Orchestrator.

Coordinates the three independent loops:
- Fast Loop (DeepSeek Voice): reads compact <2KB brief from Blackboard.
- Medium Loop (Stage UI): spotlights `active_anchor_id` and reports `user_focus`.
- Slow Loop (Gemini Worker): runs async analysis/grading and patches `live_notes`
  and `knowledge_gaps` with epoch guards to prevent stale-write race conditions.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from .doc_ingestor import IngestedDocument

VALID_GOAL_MODES = {"exam_cram", "deep_mastery", "quick_drill"}
VALID_STEPS = {"diagnose", "spotlight_read", "explain", "drill", "patch_note"}
VALID_FOCUS_STATUS = {"unseen", "viewing", "read", "confused"}


class StudyBlackboard:
    def __init__(
        self,
        *,
        session_id: str | None = None,
        storage_dir: Path | None = None,
        on_change: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._on_change = on_change
        self.storage_dir = storage_dir
        self._state: dict[str, Any] = {
            "session_id": session_id or f"study_{uuid.uuid4().hex[:8]}",
            "revision": 1,
            "epoch": 1,
            "goal_mode": "exam_cram",
            "step": "diagnose",
            "document": None,
            "active_anchor_id": "",
            "spotlight_note": "",
            "user_focus": {
                "anchor_id": "",
                "status": "unseen",
                "note": "",
                "updated_at": 0.0,
            },
            "read_anchors": [],
            "confused_anchors": [],
            "study_plan": [],
            "active_drill": None,
            "knowledge_gaps": [],
            "live_notes": [],
            "worker_status": "idle",
            "updated_at": time.time(),
        }

    def set_change_listener(self, cb: Callable[[dict[str, Any]], None] | None) -> None:
        with self._lock:
            self._on_change = cb

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def current_epoch(self) -> int:
        with self._lock:
            return int(self._state["epoch"])

    def _commit_locked(self, *, bump_epoch: bool = False) -> tuple[dict[str, Any], Callable[[dict[str, Any]], None] | None]:
        self._state["revision"] = int(self._state["revision"]) + 1
        if bump_epoch:
            self._state["epoch"] = int(self._state["epoch"]) + 1
        self._state["updated_at"] = time.time()
        snap = json.loads(json.dumps(self._state, ensure_ascii=False))
        if self.storage_dir is not None:
            try:
                self.storage_dir.mkdir(parents=True, exist_ok=True)
                out_file = self.storage_dir / f"{self._state['session_id']}.json"
                out_file.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError:
                pass
        return snap, self._on_change

    @staticmethod
    def _notify(snap: dict[str, Any], cb: Callable[[dict[str, Any]], None] | None) -> dict[str, Any]:
        if cb is not None:
            try:
                cb(snap)
            except Exception:
                pass
        return snap

    def load_document(
        self,
        doc: IngestedDocument,
        *,
        goal_mode: str = "exam_cram",
        initial_anchor_id: str | None = None,
    ) -> dict[str, Any]:
        mode = goal_mode if goal_mode in VALID_GOAL_MODES else "exam_cram"
        with self._lock:
            self._state["goal_mode"] = mode
            self._state["document"] = doc.to_dict()
            first_anchor = initial_anchor_id or (doc.anchors[0].anchor_id if doc.anchors else "")
            self._state["active_anchor_id"] = first_anchor
            self._state["step"] = "spotlight_read" if first_anchor else "diagnose"
            self._state["spotlight_note"] = (
                "Đọc nhanh mục đang sáng rồi bấm 'Đã đọc' để Eris bắt đầu giảng & ép ráp tay."
                if mode == "exam_cram"
                else "Đọc kỹ đoạn đang sáng rồi nói cho Eris biết bạn hiểu ý cốt lõi là gì."
            )
            self._state["user_focus"] = {
                "anchor_id": "",
                "status": "unseen",
                "note": "",
                "updated_at": time.time(),
            }
            self._state["read_anchors"] = []
            self._state["confused_anchors"] = []
            self._state["active_drill"] = None
            snap, cb = self._commit_locked(bump_epoch=True)
        return self._notify(snap, cb)

    def set_goal_mode(self, goal_mode: str) -> dict[str, Any]:
        mode = goal_mode if goal_mode in VALID_GOAL_MODES else "exam_cram"
        with self._lock:
            self._state["goal_mode"] = mode
            snap, cb = self._commit_locked(bump_epoch=True)
        return self._notify(snap, cb)

    def set_spotlight(
        self,
        anchor_id: str,
        *,
        step: str = "spotlight_read",
        note: str = "",
        expected_epoch: int | None = None,
    ) -> tuple[bool, dict[str, Any]]:
        """Point the Stage spotlight at a specific line/anchor. Rejects stale worker epochs."""
        with self._lock:
            if expected_epoch is not None and expected_epoch < int(self._state["epoch"]):
                return False, json.loads(json.dumps(self._state, ensure_ascii=False))
            self._state["active_anchor_id"] = str(anchor_id or "")
            if step in VALID_STEPS:
                self._state["step"] = step
            if note:
                self._state["spotlight_note"] = str(note)
            # If user hasn't already marked this new anchor read, reset focus status to unseen.
            if anchor_id and anchor_id not in self._state["read_anchors"]:
                self._state["user_focus"] = {
                    "anchor_id": anchor_id,
                    "status": "unseen",
                    "note": "",
                    "updated_at": time.time(),
                }
            snap, cb = self._commit_locked(bump_epoch=True)
        return True, self._notify(snap, cb)

    def record_user_focus(
        self,
        *,
        anchor_id: str,
        status: str,
        note: str = "",
    ) -> dict[str, Any]:
        clean_status = status if status in VALID_FOCUS_STATUS else "viewing"
        with self._lock:
            self._state["user_focus"] = {
                "anchor_id": str(anchor_id or ""),
                "status": clean_status,
                "note": str(note or "")[:400],
                "updated_at": time.time(),
            }
            if anchor_id:
                if clean_status == "read" and anchor_id not in self._state["read_anchors"]:
                    self._state["read_anchors"].append(anchor_id)
                    if anchor_id in self._state["confused_anchors"]:
                        self._state["confused_anchors"].remove(anchor_id)
                elif clean_status == "confused" and anchor_id not in self._state["confused_anchors"]:
                    self._state["confused_anchors"].append(anchor_id)
            if clean_status == "read" and anchor_id == self._state.get("active_anchor_id"):
                self._state["step"] = "explain"
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def set_drill(
        self,
        *,
        question: str,
        choices: list[str] | None = None,
        rubric: list[str] | None = None,
        anchor_id: str | None = None,
        hint: str = "",
        activate_step: bool = True,
    ) -> dict[str, Any]:
        with self._lock:
            if activate_step:
                self._state["step"] = "drill"
            self._state["active_drill"] = {
                "drill_id": f"drill_{uuid.uuid4().hex[:6]}",
                "anchor_id": anchor_id or self._state.get("active_anchor_id", ""),
                "question": str(question),
                "choices": [str(c) for c in (choices or [])[:6]],
                "rubric": [str(r) for r in (rubric or [])[:8]],
                "hint": str(hint or ""),
                "user_answer": "",
                "evaluation": None,
                "created_at": time.time(),
            }
            snap, cb = self._commit_locked(bump_epoch=True)
        return self._notify(snap, cb)

    def record_drill_answer(self, answer: str) -> dict[str, Any]:
        with self._lock:
            if not isinstance(self._state.get("active_drill"), dict):
                self._state["active_drill"] = {
                    "drill_id": f"drill_{uuid.uuid4().hex[:6]}",
                    "anchor_id": self._state.get("active_anchor_id", ""),
                    "question": "",
                    "choices": [],
                    "rubric": [],
                    "hint": "",
                    "user_answer": "",
                    "evaluation": None,
                    "created_at": time.time(),
                }
            self._state["active_drill"]["user_answer"] = str(answer or "")[:4000]
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def record_drill_evaluation(
        self,
        *,
        score: float,
        max_score: float,
        feedback: str,
        missing_points: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if isinstance(self._state.get("active_drill"), dict):
                self._state["active_drill"]["evaluation"] = {
                    "score": float(score),
                    "max_score": float(max_score),
                    "feedback": str(feedback),
                    "missing_points": [str(x) for x in (missing_points or [])[:8]],
                    "graded_at": time.time(),
                }
            self._state["step"] = "patch_note"
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def add_knowledge_gap(
        self,
        *,
        topic: str,
        mistake: str,
        anchor_id: str = "",
        severity: str = "high",
    ) -> dict[str, Any]:
        with self._lock:
            gap = {
                "id": f"gap_{uuid.uuid4().hex[:6]}",
                "anchor_id": anchor_id or self._state.get("active_anchor_id", ""),
                "topic": str(topic)[:120],
                "mistake": str(mistake)[:360],
                "severity": severity if severity in {"low", "medium", "high"} else "medium",
                "resolved": False,
                "created_at": time.time(),
            }
            self._state["knowledge_gaps"].append(gap)
            self._state["knowledge_gaps"] = self._state["knowledge_gaps"][-30:]
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def patch_live_note(
        self,
        *,
        title: str,
        content: str,
        tag: str = "summary",
        anchor_id: str = "",
    ) -> dict[str, Any]:
        clean_tag = tag if tag in {"rule", "trap", "gap_fix", "summary"} else "summary"
        with self._lock:
            note = {
                "id": f"note_{uuid.uuid4().hex[:6]}",
                "title": str(title)[:120],
                "content": str(content)[:1200],
                "tag": clean_tag,
                "anchor_id": anchor_id or self._state.get("active_anchor_id", ""),
                "created_at": time.time(),
            }
            self._state["live_notes"].append(note)
            self._state["live_notes"] = self._state["live_notes"][-40:]
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def set_study_plan(self, plan: list[dict[str, Any]], *, worker_status: str = "ready") -> dict[str, Any]:
        with self._lock:
            self._state["study_plan"] = list(plan)[:20]
            self._state["worker_status"] = worker_status
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def set_worker_status(self, status: str) -> dict[str, Any]:
        with self._lock:
            self._state["worker_status"] = str(status)
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def get_anchor(self, anchor_id: str) -> dict[str, Any] | None:
        with self._lock:
            doc = self._state.get("document") or {}
            for a in doc.get("anchors") or []:
                if a.get("anchor_id") == anchor_id:
                    return dict(a)
            return None

    def export_markdown(self) -> str:
        """Render the living notes + unresolved knowledge gaps into a clean Markdown study sheet."""
        snap = self.snapshot()
        doc = snap.get("document") or {}
        lines = [
            f"# Sổ tay sống: {doc.get('title') or 'Phiên học cùng Eris'}",
            f"- **Chế độ học:** `{snap.get('goal_mode')}`",
            f"- **Tiến độ đọc:** {len(snap.get('read_anchors') or [])} / {doc.get('anchor_count', 0)} đoạn",
            "",
        ]
        if snap.get("live_notes"):
            lines.append("## 1. Tri thức & Quy tắc đã rút gọn")
            for n in snap["live_notes"]:
                badge = n.get("tag", "summary").upper()
                ref = f" (`{n['anchor_id']}`)" if n.get("anchor_id") else ""
                lines.append(f"### [{badge}] {n.get('title', '')}{ref}")
                lines.append(str(n.get("content", "")))
                lines.append("")
        gaps = [g for g in (snap.get("knowledge_gaps") or []) if not g.get("resolved")]
        if gaps:
            lines.append("## 2. Lỗi hay vấp cần nhớ (Knowledge Gaps)")
            for g in gaps:
                lines.append(f"- **{g.get('topic', '')}** (`{g.get('anchor_id', '')}`): {g.get('mistake', '')}")
            lines.append("")
        if doc.get("toc"):
            lines.append("## 3. Mục lục tra nhanh")
            for item in doc["toc"]:
                lines.append(f"- Tr. {item.get('page', 1)} (`{item.get('anchor_id')}`): {item.get('section')}")
            lines.append("")
        return "\n".join(lines).strip() + "\n"
