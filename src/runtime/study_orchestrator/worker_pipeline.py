# -*- coding: utf-8 -*-
"""Slow-Loop Background Worker Pipeline (Gemini Worker + Deterministic Offline Fallback).

Runs asynchronously off the voice path so DeepSeek never stalls:
1. Compiles an ingested document according to `goal_mode` (`exam_cram`, `deep_mastery`,
   `quick_drill`) into a prioritized `study_plan` and starter `live_notes`.
2. Evaluates user drill answers against rubric points, records `knowledge_gaps`,
   and automatically patches `live_notes` on the Shared Blackboard.
"""
from __future__ import annotations

import json
import os
import re
import threading
from typing import Any, Callable

import requests

from .blackboard import StudyBlackboard


class StudyWorkerPipeline:
    def __init__(
        self,
        blackboard: StudyBlackboard,
        *,
        gemini_url: str | None = None,
        gemini_model: str | None = None,
        llm_caller: Callable[[str], str] | None = None,
        timeout_sec: float = 18.0,
    ) -> None:
        self.bb = blackboard
        self.gemini_url = (gemini_url or os.getenv("ERIS_GEMINI_DOCKER_URL") or "http://127.0.0.1:8000/v1").rstrip("/")
        self.gemini_model = (gemini_model or os.getenv("ERIS_GEMINI_TOOL_MODEL") or "gemini-4-hydrogen").strip()
        self._llm_caller = llm_caller
        self.timeout_sec = max(3.0, float(timeout_sec))

    def _call_gemini(self, prompt: str) -> str | None:
        if self._llm_caller is not None:
            try:
                return str(self._llm_caller(prompt) or "")
            except Exception:
                return None
        try:
            # Gemini Web Docker hangs on `role: system`, so always send a single `user` message.
            resp = requests.post(
                f"{self.gemini_url}/chat/completions",
                json={
                    "model": self.gemini_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                },
                timeout=self.timeout_sec,
            )
            if resp.status_code >= 400:
                return None
            data = resp.json()
            return str(data["choices"][0]["message"]["content"] or "")
        except Exception:
            return None

    @staticmethod
    def _extract_json(raw: str) -> dict[str, Any] | None:
        if not raw:
            return None
        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return None
        try:
            parsed = json.loads(m.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None

    def compile_document_sync(self, *, use_llm: bool = True) -> dict[str, Any]:
        snap = self.bb.snapshot()
        doc = snap.get("document") or {}
        anchors: list[dict[str, Any]] = list(doc.get("anchors") or [])
        goal_mode = str(snap.get("goal_mode") or "exam_cram")
        if not anchors:
            self.bb.set_worker_status("idle")
            return {"plan_count": 0, "notes_added": 0, "source": "empty"}

        self.bb.set_worker_status("compiling")
        plan: list[dict[str, Any]] = []
        notes: list[dict[str, Any]] = []
        source = "deterministic"

        if use_llm:
            compact_lines = "\n".join(
                f"[{a['anchor_id']}|p{a['page']}|{a['kind']}] {a['text'][:160]}"
                for a in anchors[:70]
            )
            prompt = (
                "Bạn là Worker biên dịch tri thức hậu trường cho gia sư Eris. "
                f"Mục tiêu học hiện tại: {goal_mode}.\n"
                "Hãy chọn tối đa 6 anchor quan trọng nhất để hướng dẫn người học theo đúng mục tiêu, "
                "và rút ra 2-3 ghi chú cốt lõi (quy tắc/bẫy điểm).\n"
                "Trả về DUY NHẤT JSON hợp lệ:\n"
                '{"study_plan":[{"anchor_id":"...","reason":"...","action":"read|drill"}],'
                '"live_notes":[{"title":"...","content":"...","tag":"rule|trap|summary","anchor_id":"..."}]}\n\n'
                f"Tài liệu:\n{compact_lines}"
            )
            raw = self._call_gemini(prompt)
            parsed = self._extract_json(raw or "")
            if parsed:
                valid_ids = {a["anchor_id"] for a in anchors}
                for item in parsed.get("study_plan") or []:
                    if isinstance(item, dict) and item.get("anchor_id") in valid_ids:
                        plan.append(
                            {
                                "anchor_id": str(item["anchor_id"]),
                                "reason": str(item.get("reason") or "")[:180],
                                "action": str(item.get("action") or "read"),
                            }
                        )
                for n in parsed.get("live_notes") or []:
                    if isinstance(n, dict) and n.get("title") and n.get("content"):
                        notes.append(n)
                if plan:
                    source = "gemini"

        if not plan:
            # Deterministic priority based on goal_mode
            if goal_mode == "exam_cram":
                priority_kinds = ("rule", "heading", "table", "bullet", "paragraph")
            elif goal_mode == "quick_drill":
                priority_kinds = ("rule", "table", "bullet", "heading", "paragraph")
            else:
                priority_kinds = ("heading", "paragraph", "rule", "bullet", "table")

            scored = sorted(
                anchors,
                key=lambda a: (priority_kinds.index(a["kind"]) if a["kind"] in priority_kinds else 9, a["line_no"]),
            )
            for a in scored[:6]:
                plan.append(
                    {
                        "anchor_id": a["anchor_id"],
                        "reason": f"[{a['section']}] {a['text'][:95]}",
                        "action": "drill" if a["kind"] == "rule" else "read",
                    }
                )
            for a in [x for x in anchors if x["kind"] == "rule"][:3]:
                notes.append(
                    {
                        "title": a["section"][:70],
                        "content": a["text"][:280],
                        "tag": "trap" if any(k in a["text"].lower() for k in ("bẫy", "sai", "ẩn", "quên")) else "rule",
                        "anchor_id": a["anchor_id"],
                    }
                )

        self.bb.set_study_plan(plan, worker_status="ready")
        for n in notes:
            self.bb.patch_live_note(
                title=str(n.get("title") or "Ghi chú"),
                content=str(n.get("content") or ""),
                tag=str(n.get("tag") or "summary"),
                anchor_id=str(n.get("anchor_id") or ""),
            )
        return {"plan_count": len(plan), "notes_added": len(notes), "source": source}

    def compile_document_async(self, *, use_llm: bool = True) -> threading.Thread:
        t = threading.Thread(target=self.compile_document_sync, kwargs={"use_llm": use_llm}, daemon=True)
        t.start()
        return t

    def evaluate_drill_sync(self, answer: str, *, use_llm: bool = True) -> dict[str, Any]:
        snap = self.bb.snapshot()
        drill = snap.get("active_drill") or {}
        rubric: list[str] = list(drill.get("rubric") or [])
        question = str(drill.get("question") or "")
        anchor_id = str(drill.get("anchor_id") or snap.get("active_anchor_id") or "")
        self.bb.record_drill_answer(answer)
        self.bb.set_worker_status("grading")

        score = 0.0
        max_score = float(max(1, len(rubric) or 4))
        missing: list[str] = []
        feedback = ""

        if use_llm and question:
            prompt = (
                "Bạn là Worker chấm bài hậu trường cho Eris. Chấm sát thang điểm, chỉ rõ ý bị thiếu.\n"
                f"Câu hỏi: {question}\n"
                f"Thang điểm / Ý bắt buộc: {json.dumps(rubric, ensure_ascii=False)}\n"
                f"Câu trả lời của người học: {answer}\n"
                "Trả về DUY NHẤT JSON:\n"
                '{"score": 2.5, "max_score": 4.0, "missing_points": ["..."], "feedback": "...", "note_fix": "..."}'
            )
            parsed = self._extract_json(self._call_gemini(prompt) or "")
            if parsed and "score" in parsed:
                score = float(parsed.get("score", 0.0))
                max_score = float(parsed.get("max_score", max_score))
                missing = [str(x) for x in (parsed.get("missing_points") or [])]
                feedback = str(parsed.get("feedback") or "")
                note_fix = str(parsed.get("note_fix") or "")
                self.bb.record_drill_evaluation(
                    score=score, max_score=max_score, feedback=feedback, missing_points=missing
                )
                for m in missing[:3]:
                    self.bb.add_knowledge_gap(topic=question[:60], mistake=f"Thiếu ý: {m}", anchor_id=anchor_id)
                if note_fix:
                    self.bb.patch_live_note(
                        title=f"Vá lỗi: {question[:50]}",
                        content=note_fix,
                        tag="gap_fix",
                        anchor_id=anchor_id,
                    )
                self.bb.set_worker_status("ready")
                return {"score": score, "max_score": max_score, "missing_points": missing, "feedback": feedback}

        # Deterministic rubric matcher fallback
        lower_ans = str(answer or "").lower()
        if rubric:
            matched = 0
            for pt in rubric:
                tokens = [w for w in re.findall(r"[a-zà-ỹ0-9]+", pt.lower()) if len(w) >= 3]
                hit = sum(1 for w in tokens if w in lower_ans)
                if tokens and hit >= max(1, len(tokens) // 3):
                    matched += 1
                else:
                    missing.append(pt)
            score = round(max_score * (matched / len(rubric)), 2)
        else:
            score = max_score if len(lower_ans.strip()) >= 12 else round(max_score * 0.25, 2)
            if score < max_score:
                missing.append("Cần trình bày đầy đủ ý chính hơn.")

        if missing:
            feedback = f"Đạt {score}/{max_score}. Còn thiếu: " + "; ".join(missing[:3])
            for m in missing[:3]:
                self.bb.add_knowledge_gap(
                    topic=(question or "Bài tập ráp tay")[:60],
                    mistake=f"Bỏ sót ý: {m}",
                    anchor_id=anchor_id,
                )
            self.bb.patch_live_note(
                title="Lỗi vừa vấp cần nhớ",
                content="Đừng quên các ý sau khi làm bài: " + " · ".join(missing[:4]),
                tag="gap_fix",
                anchor_id=anchor_id,
            )
        else:
            feedback = f"Chuẩn chỉnh! Đạt trọn {score}/{max_score} điểm."

        self.bb.record_drill_evaluation(
            score=score, max_score=max_score, feedback=feedback, missing_points=missing
        )
        self.bb.set_worker_status("ready")
        return {"score": score, "max_score": max_score, "missing_points": missing, "feedback": feedback}

    def evaluate_drill_async(self, answer: str, *, use_llm: bool = True) -> threading.Thread:
        t = threading.Thread(target=self.evaluate_drill_sync, args=(answer,), kwargs={"use_llm": use_llm}, daemon=True)
        t.start()
        return t
