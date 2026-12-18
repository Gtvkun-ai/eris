# -*- coding: utf-8 -*-
"""Shared Blackboard for Eris Study Orchestrator.

Coordinates the three independent loops:
- Fast Loop (DeepSeek Voice): reads a compact brief from Blackboard.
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

from . import learner
from .study_context import StudyContext, current_pdf_page
from .doc_ingestor import IngestedDocument
from .notebook_writer import render_living_notebook_markdown, save_living_notebook

VALID_GOAL_MODES = {"exam_cram", "deep_mastery", "quick_drill"}
VALID_STEPS = {"diagnose", "spotlight_read", "explain", "drill", "patch_note"}
VALID_FOCUS_STATUS = {"unseen", "viewing", "read", "confused"}


class StudyBlackboard:
    def __init__(
        self,
        *,
        session_id: str | None = None,
        storage_dir: Path | None = None,
        notebooks_dir: Path | None = None,
        on_change: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._render_changed = threading.Condition(self._lock)
        self._on_change = on_change
        self.storage_dir = storage_dir
        self._profile: Path | None = None
        self.notebooks_dir = notebooks_dir
        self._state: dict[str, Any] = {
            "session_id": session_id or f"study_{uuid.uuid4().hex[:8]}",
            "revision": 1,
            "epoch": 1,
            "goal_mode": "deep_mastery",
            "step": "diagnose",
            "document": None,
            "learner": {},
            "lesson_focus": {},
            "learning_contract": {
                "purpose": "",
                "deadline": "",
                "prior_level": "",
                "energy": "normal",
                "focus_chapters": [],
                "negotiated": False,
            },
            "knowledge_map": {
                "title": "",
                "source_path": "",
                "total_pages": 0,
                "core_10": [],
                "atlas_20": [],
                "reference_70": [],
            },
            "prefetched_topics": {},
            "active_skeleton": None,
            "ready_inbox": [],
            "notebook_path": "",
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
            "pdf_view": {
                "path": "",
                "filename": "",
                "page": 1,
                "total_pages": 0,
                "chapters": [],
                "highlight_quote": "",
                "highlight_label": "",
            },
            "concept_card": None,
            "user_viewing": {
                "tab": "pdf",
                "page": 1,
                "selected_text": "",
                "visible_excerpt": "",
                "updated_at": 0.0,
            },
            "active_tab": "pdf",
            "worker_status": "idle",
            "worker_job_label": "",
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
                "concept": StudyContext(self._state).focus,
                "page": current_pdf_page(self._state),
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
                drill = self._state["active_drill"]
                if drill.get("concept") and drill.get("user_answer") and max_score > 0:
                    kind = "applied" if score >= max_score and not missing_points else "confused"
                    observation = learner.evidence_from_turn(
                        dict(concept=drill["concept"], kind=kind, evidence=drill["user_answer"][:320],
                             reason=feedback or "Bài luyện tập"), drill["user_answer"])
                    if observation:
                        learner.record(self._state["learner"], drill["concept"], kind,
                                       observation["evidence"], drill["page"], feedback)
                        self._save_progress_locked()
            self._state["step"] = "patch_note"
            snap, cb = self._commit_locked(bump_epoch=False)
        self.sync_notebook_to_disk()
        return self._notify(self.snapshot(), cb)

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
        self.sync_notebook_to_disk()
        return self._notify(self.snapshot(), cb)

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
        self.sync_notebook_to_disk()
        return self._notify(self.snapshot(), cb)

    def set_study_plan(self, plan: list[dict[str, Any]], *, worker_status: str = "ready") -> dict[str, Any]:
        with self._lock:
            self._state["study_plan"] = list(plan)[:20]
            self._state["worker_status"] = worker_status
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def set_worker_status(self, status: str, *, job_label: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._state["worker_status"] = str(status)
            if job_label is not None:
                self._state["worker_job_label"] = str(job_label)[:160]
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def update_learning_contract(
        self,
        *,
        purpose: str | None = None,
        deadline: str | None = None,
        prior_level: str | None = None,
        energy: str | None = None,
        focus_chapters: list[str] | None = None,
        negotiated: bool | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            c = dict(self._state.get("learning_contract") or {})
            if purpose is not None:
                c["purpose"] = str(purpose)[:240]
            if deadline is not None:
                c["deadline"] = str(deadline)[:120]
            if prior_level is not None:
                c["prior_level"] = str(prior_level)[:200]
            if energy is not None:
                c["energy"] = str(energy)[:40]
            if focus_chapters is not None:
                c["focus_chapters"] = [str(x)[:80] for x in focus_chapters[:12]]
            if negotiated is not None:
                c["negotiated"] = bool(negotiated)
            else:
                c["negotiated"] = bool(c.get("purpose") or c.get("prior_level"))
            self._state["learning_contract"] = c
            self._save_progress_locked()
            snap, cb = self._commit_locked(bump_epoch=False)
        self.sync_notebook_to_disk()
        return self._notify(snap, cb)

    def set_knowledge_map(
        self,
        *,
        title: str,
        source_path: str,
        total_pages: int,
        core_10: list[dict[str, Any]],
        atlas_20: list[dict[str, Any]],
        reference_70: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self._lock:
            self._state["knowledge_map"] = {
                "title": str(title)[:140],
                "source_path": str(source_path),
                "total_pages": int(total_pages),
                "core_10": list(core_10)[:10],
                "atlas_20": list(atlas_20)[:14],
                "reference_70": list(reference_70)[:40],
            }
            snap, cb = self._commit_locked(bump_epoch=False)
        self.sync_notebook_to_disk()
        return self._notify(snap, cb)

    def update_core_topic(
        self,
        topic_id: str,
        *,
        status: str | None = None,
        pain_point: str | None = None,
        core_idea: str | None = None,
        user_own_words: str | None = None,
        interview_trap: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            kmap = self._state.get("knowledge_map") or {}
            core = list(kmap.get("core_10") or [])
            for item in core:
                if str(item.get("id")) == str(topic_id) or str(item.get("title")).lower() == str(topic_id).lower():
                    if status in {"pending", "discussing", "understood"}:
                        item["status"] = status
                    if pain_point:
                        item["pain_point"] = str(pain_point)[:320]
                    if core_idea:
                        item["core_idea"] = str(core_idea)[:400]
                    if user_own_words:
                        item["user_own_words"] = str(user_own_words)[:320]
                    if interview_trap:
                        item["interview_trap"] = str(interview_trap)[:260]
                    break
            kmap["core_10"] = core
            self._state["knowledge_map"] = kmap
            snap, cb = self._commit_locked(bump_epoch=False)
        self.sync_notebook_to_disk()
        return self._notify(snap, cb)

    def store_prefetched_topic(self, topic_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cache = dict(self._state.get("prefetched_topics") or {})
            cache[str(topic_id)] = {**payload, "cached_at": round(time.time(), 2)}
            # Keep last 8 prefetched topics bounded
            if len(cache) > 8:
                oldest = sorted(cache.items(), key=lambda kv: float(kv[1].get("cached_at", 0)))[0][0]
                cache.pop(oldest, None)
            self._state["prefetched_topics"] = cache
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def push_ready_inbox(self, kind: str, summary: str, *, detail: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            entry = {
                "id": f"msg_{uuid.uuid4().hex[:6]}",
                "kind": str(kind)[:40],
                "summary": str(summary)[:260],
                "detail": detail or {},
                "consumed": False,
                "created_at": round(time.time(), 3),
            }
            inbox = list(self._state.get("ready_inbox") or [])
            inbox.append(entry)
            self._state["ready_inbox"] = inbox[-12:]
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def consume_ready_inbox(self) -> list[dict[str, Any]]:
        with self._lock:
            inbox = list(self._state.get("ready_inbox") or [])
            fresh = [dict(x) for x in inbox if not x.get("consumed")]
            for x in inbox:
                x["consumed"] = True
            self._state["ready_inbox"] = inbox
            snap, cb = self._commit_locked(bump_epoch=False)
        self._notify(snap, cb)
        return fresh

    def _save_progress_locked(self) -> None:
        try:
            learner.persist(self._profile, self._state)
        except OSError as exc:
            self._state["progress_error"] = str(exc)[:120]
        else:
            self._state.pop("progress_error", None)

    def _bind_book_locked(self, path: str) -> None:
        switching = bool(self._state["pdf_view"].get("path"))
        self._profile = learner.profile_path(self.storage_dir, path)
        saved = learner.restore(self._profile)
        self._state.update(learner=saved.get("learner", {}), lesson_focus=saved.get("lesson_focus", {}))
        if switching:
            self._state.update(
                notebook_path="", knowledge_gaps=[], live_notes=[], concept_card=None,
                active_drill=None, prefetched_topics={}, ready_inbox=[], study_plan=[],
                document=None, active_anchor_id="", read_anchors=[], confused_anchors=[],
                learning_contract=dict(purpose="", prior_level="", deadline="", energy="normal",
                                       negotiated=False, focus_chapters=[]),
            )
            if self._state.get("knowledge_map", {}).get("source_path") != path:
                self._state["knowledge_map"] = {}
        if saved.get("learning_contract"):
            self._state["learning_contract"].update(saved["learning_contract"])

    def record_lesson(
        self, *, token: str, concept: str = "", source_term: str = "", observations: list[dict] | None = None,
    ) -> bool:
        """Commit evidence for the page that prompted it, never a later navigation."""
        with self._lock:
            context = StudyContext(self._state)
            if not token or context.token != token or not context.pdf.get("path"):
                return False
            ledger = self._state["learner"]
            changed = False
            assessed = set()
            for item in (observations or [])[:3]:
                if not isinstance(item, dict) or item.get("kind") not in ("confused", "explained", "applied"):
                    continue
                key = learner.clean(item.get("concept")).casefold()
                if not key or key in assessed:
                    continue
                assessed.add(key)
                recorded = learner.record(ledger, item.get("concept"), item["kind"], item.get("evidence"),
                                          context.page, item.get("reason", ""))
                changed |= recorded
                drill = self._state.get("active_drill") or {}
                if recorded and drill.get("concept") and drill["concept"].casefold() == item["concept"].casefold():
                    self._state["active_drill"] = None
                    self._state["step"] = "explain"
            if concept:
                focus = {"concept": learner.clean(concept)[:100], "page": context.page}
                changed |= focus != self._state["lesson_focus"]
                self._state["lesson_focus"] = focus
                changed |= learner.record(ledger, concept, "seen", "", context.page)
                if source_term and ledger[concept.casefold()].get("source_term") != source_term:
                    ledger[concept.casefold()]["source_term"] = source_term
                    changed = True
            if not changed:
                return True
            self._save_progress_locked()
            snap, cb = self._commit_locked()
        self._notify(snap, cb)
        if observations:
            self.sync_notebook_to_disk()
        return True

    def set_pdf_view(
        self,
        *,
        path: str | None = None,
        page: int | None = None,
        total_pages: int | None = None,
        chapters: list[dict[str, Any]] | None = None,
        highlight_quote: str | None = None,
        highlight_label: str | None = None,
        activate_tab: bool = True,
        expected_token: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if expected_token and StudyContext(self._state).token != expected_token:
                return {}
            pv = dict(self._state.get("pdf_view") or {})
            new_file = path is not None and str(path) != pv.get("path")
            if new_file:
                self._bind_book_locked(str(path))
                pv.update(page=1, total_pages=0, chapters=[])
                self._state["active_skeleton"] = None
            navigate = new_file or (page is not None and page != pv.get("page")) or highlight_quote is not None
            if navigate:
                if self._state.get("active_drill") and self._state["active_drill"].get("page") != page:
                    self._state.update(active_drill=None, step="explain")
                pv.update(
                    render_id=uuid.uuid4().hex, render_status="pending", highlighted=False,
                    highlight_quote="", highlight_label="",
                )
                self._state["user_viewing"].update(selected_text="", visible_excerpt="", updated_at=0.0)
                self._render_changed.notify_all()
            if path is not None:
                pv["path"] = str(path)
                pv["filename"] = Path(path).name if path else ""
            if page is not None:
                pv["page"] = max(1, int(page))
            if total_pages is not None:
                pv["total_pages"] = max(0, int(total_pages))
            if chapters is not None:
                pv["chapters"] = list(chapters)[:30]
            if highlight_quote is not None:
                pv["highlight_quote"] = str(highlight_quote)[:400]
            if highlight_label is not None:
                pv["highlight_label"] = str(highlight_label)[:160]
            self._state["pdf_view"] = pv
            self._state["user_viewing"]["page"] = pv["page"]
            if activate_tab:
                self._state["active_tab"] = "pdf"
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def wait_for_render(self, render_id: str, timeout: float) -> dict[str, Any]:
        with self._render_changed:
            def finished() -> bool:
                pv = self._state["pdf_view"]
                return pv.get("render_id") != render_id or pv.get("render_status") != "pending"

            self._render_changed.wait_for(finished, timeout)
            return dict(self._state["pdf_view"])

    def set_concept_card(
        self,
        *,
        title: str,
        markdown: str,
        kicker: str = "KIẾN THỨC NỀN",
        trap: str = "",
        question: str = "",
        activate_tab: bool = True,
    ) -> dict[str, Any]:
        with self._lock:
            self._state["concept_card"] = {
                "title": str(title)[:140],
                "kicker": str(kicker)[:60],
                "markdown": str(markdown)[:6000],
                "trap": str(trap)[:400],
                "question": str(question)[:300],
                "updated_at": round(time.time(), 2),
            }
            if activate_tab:
                self._state["active_tab"] = "concept"
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def set_active_tab(self, tab: str) -> dict[str, Any]:
        clean = tab if tab in {"pdf", "concept", "notebook", "lab"} else "pdf"
        with self._lock:
            self._state["active_tab"] = clean
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def set_skeleton(
        self,
        *,
        scope: str,
        start_page: int,
        end_page: int,
        angle: str = "",
        stops: list[dict[str, Any]] | None = None,
        skip_notes: str = "",
        engine: str = "gemini",
    ) -> dict[str, Any]:
        """Store a private background skeleton for Eris (kept off the UI so the user stays hands-free)."""
        clean_stops: list[dict[str, Any]] = []
        for s in (stops or [])[:6]:
            if not isinstance(s, dict) or not s.get("title"):
                continue
            clean_stops.append(
                {
                    "page": max(1, int(s.get("page") or start_page or 1)),
                    "title": str(s.get("title") or "")[:90],
                    "gist": str(s.get("gist") or "")[:140],
                }
            )
        with self._lock:
            self._state["active_skeleton"] = {
                "scope": str(scope or "")[:90],
                "start_page": max(1, int(start_page or 1)),
                "end_page": max(1, int(end_page or start_page or 1)),
                "angle": str(angle or "")[:80],
                "stops": clean_stops,
                "skip_notes": str(skip_notes or "")[:200],
                "engine": engine,
                "updated_at": round(time.time(), 2),
            }
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def update_user_viewing(
        self,
        *,
        tab: str | None = None,
        page: int | None = None,
        selected_text: str | None = None,
        visible_excerpt: str | None = None,
        render_id: str | None = None,
        rendered: bool | None = None,
        highlighted: bool = False,
    ) -> dict[str, Any]:
        """0ms silent telemetry from Focus Desk so Eris knows what the user sees without Vision."""
        with self._lock:
            pv = dict(self._state.get("pdf_view") or {})
            if rendered is not None and not render_id:
                return {}
            if render_id is not None and render_id != pv.get("render_id"):
                return {}
            uv = dict(self._state.get("user_viewing") or {})
            if tab is not None and tab in {"pdf", "concept", "notebook", "lab"}:
                uv["tab"] = tab
                self._state["active_tab"] = tab
            if page is not None:
                uv["page"] = max(1, int(page))
                if pv.get("path"):
                    if uv["page"] != pv["page"]:
                        pv.update(page=uv["page"], highlight_quote="", highlight_label="", highlighted=False,
                                  render_status="pending")
                        uv.update(selected_text="", visible_excerpt="")
                    if rendered is not None:
                        pv["render_status"] = "rendered" if rendered else "failed"
                        pv["highlighted"] = bool(rendered and highlighted and pv.get("highlight_quote"))
                    self._state["pdf_view"] = pv
                    self._render_changed.notify_all()
            if selected_text is not None:
                uv["selected_text"] = str(selected_text).strip()[:500]
            if visible_excerpt is not None:
                uv["visible_excerpt"] = str(visible_excerpt).strip()[:600]
            uv["updated_at"] = round(time.time(), 3)
            self._state["user_viewing"] = uv
            snap, cb = self._commit_locked(bump_epoch=False)
        return self._notify(snap, cb)

    def sync_notebook_to_disk(self, *, force: bool = False) -> str:
        if self.notebooks_dir is None:
            return ""
        snap = self.snapshot()
        # Earned Notebook rule: don't prematurely spam a 50-line .md file before user actually learns/saves something
        has_earned_content = bool(
            snap.get("live_notes")
            or any(v["level"] != "seen" for v in snap.get("learner", {}).values())
            or snap.get("knowledge_gaps")
            or any(c.get("status") in {"discussing", "understood"} or c.get("user_own_words") for c in (snap.get("knowledge_map") or {}).get("core_10") or [])
            or (snap.get("learning_contract") or {}).get("negotiated")
        )
        if not force and not has_earned_content:
            return ""
        try:
            written = save_living_notebook(snap, notebooks_dir=self.notebooks_dir)
            with self._lock:
                if self._state.get("notebook_path") != str(written):
                    self._state["notebook_path"] = str(written)
                    snap2, cb = self._commit_locked(bump_epoch=False)
                    self._notify(snap2, cb)
            return str(written)
        except OSError:
            return ""

    def get_anchor(self, anchor_id: str) -> dict[str, Any] | None:
        with self._lock:
            doc = self._state.get("document") or {}
            for a in doc.get("anchors") or []:
                if a.get("anchor_id") == anchor_id:
                    return dict(a)
            return None

    def export_markdown(self) -> str:
        """Render the complete 3-tier Living Markdown Notebook."""
        return render_living_notebook_markdown(self.snapshot())
