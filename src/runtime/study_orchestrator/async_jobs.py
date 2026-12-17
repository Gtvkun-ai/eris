# -*- coding: utf-8 -*-
"""Non-Blocking Dual-Brain Background Job Manager & Rolling Prefetcher.

Decouples heavy document analysis (Gemini Worker) from live conversation (DeepSeek Eris):
- `dispatch_triage(...)` returns immediately (<30ms) so Eris talks, checks in, and negotiates
  the Learning Contract while the worker scans a 400-page PDF, splits knowledge into 3 tiers
  (10% Core / 20% Atlas / 70% Lookup), and writes a real `.md` Living Notebook on disk.
- `dispatch_prefetch_topic(...)` silently reads ahead Core Topic N+1 while Eris & user discuss
  Core Topic N, eliminating latency between topics.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

import requests

from .blackboard import StudyBlackboard
from .doc_ingestor import ingest_document, scan_document_structure


class StudyBackgroundManager:
    def __init__(
        self,
        blackboard: StudyBlackboard,
        *,
        gemini_url: str | None = None,
        gemini_model: str | None = None,
        llm_caller: Callable[[str], str] | None = None,
        on_milestone: Callable[[str, str, dict[str, Any]], None] | None = None,
        timeout_sec: float = 24.0,
    ) -> None:
        self.bb = blackboard
        self.gemini_url = (gemini_url or os.getenv("ERIS_GEMINI_DOCKER_URL") or "http://127.0.0.1:8000/v1").rstrip("/")
        self.gemini_model = (gemini_model or os.getenv("ERIS_GEMINI_TOOL_MODEL") or "gemini-4-hydrogen").strip()
        self._llm_caller = llm_caller
        self._on_milestone = on_milestone
        self.timeout_sec = max(4.0, float(timeout_sec))
        self._job_lock = threading.Lock()
        self._active_threads: list[threading.Thread] = []

    def _call_gemini(self, prompt: str) -> str | None:
        if self._llm_caller is not None:
            try:
                return str(self._llm_caller(prompt) or "")
            except Exception:
                return None
        try:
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
            return str(resp.json()["choices"][0]["message"]["content"] or "")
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
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None

    def _build_3tier_map(
        self,
        structure: dict[str, Any],
        *,
        contract: dict[str, Any],
        use_llm: bool,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], str]:
        chapters: list[dict[str, Any]] = list(structure.get("chapters") or [])
        hints: list[int] = list(structure.get("filename_chapter_hints") or [])
        focus_chapters = [str(x).lower() for x in (contract.get("focus_chapters") or [])]

        # Identify priority chapters from contract or filename hints (e.g. Ch6_7_8_10)
        priority_chs: list[dict[str, Any]] = []
        secondary_chs: list[dict[str, Any]] = []
        for ch in chapters:
            ch_num = int(ch.get("number") or 0)
            ch_title_l = str(ch.get("title") or "").lower()
            is_pri = (
                (hints and ch_num in hints)
                or any(fc in ch_title_l or fc == str(ch_num) for fc in focus_chapters)
            )
            if is_pri:
                priority_chs.append(ch)
            else:
                secondary_chs.append(ch)
        if not priority_chs:
            priority_chs = chapters[:5]
            secondary_chs = chapters[5:]

        core_10: list[dict[str, Any]] = []
        atlas_20: list[dict[str, Any]] = []
        reference_70: list[dict[str, Any]] = []
        engine = "deterministic"

        if use_llm and chapters:
            ch_lines = "\n".join(
                f"- Ch.{c['number']} {c['title']} (Tr. {c['start_page']}-{c['end_page']}): "
                + "; ".join((c.get("sample_topics") or [])[:4])
                for c in (priority_chs + secondary_chs)[:18]
            )
            prompt = (
                "Bạn là Worker biên dịch sư phạm cho gia sư Eris. "
                "Đừng ép người học nhồi cả cuốn sách dày! Hãy phân tách cấu trúc tài liệu thành 3 tầng:\n"
                "1) `core_10` (4-5 trục bản chất quan trọng nhất PHẢI hiểu từ 'cơn đau -> lời giải', ưu tiên các chương trọng tâm).\n"
                "2) `atlas_20` (4-5 cặp so sánh / bản đồ kết nối ngắn để gắn mốc tư duy).\n"
                "3) `reference_70` (các chương/chi tiết còn lại chỉ cần để tra cứu, ghi rõ trang).\n"
                f"Hợp đồng học hiện tại: {json.dumps(contract, ensure_ascii=False)}\n"
                f"Chương gợi ý từ tên file: {hints}\n"
                "Trả về DUY NHẤT JSON hợp lệ:\n"
                '{"core_10":[{"id":"core_1","title":"...","pain_point":"...","core_idea":"...","interview_trap":"...","pages":"173-185","start_page":173,"end_page":185}],'
                '"atlas_20":[{"title":"...","summary":"...","pages":"..."}],'
                '"reference_70":[{"title":"...","pages":"...","summary":"..."}]}\n\n'
                f"Cấu trúc tài liệu ({structure.get('total_pages')} trang):\n{ch_lines}"
            )
            parsed = self._extract_json(self._call_gemini(prompt) or "")
            if parsed and isinstance(parsed.get("core_10"), list) and parsed["core_10"]:
                for idx, c in enumerate(parsed["core_10"][:6], start=1):
                    if not isinstance(c, dict) or not c.get("title"):
                        continue
                    core_10.append(
                        {
                            "id": str(c.get("id") or f"core_{idx}"),
                            "title": str(c["title"])[:100],
                            "pain_point": str(c.get("pain_point") or "")[:260],
                            "core_idea": str(c.get("core_idea") or "")[:320],
                            "interview_trap": str(c.get("interview_trap") or "")[:240],
                            "pages": str(c.get("pages") or ""),
                            "start_page": int(c.get("start_page") or 1),
                            "end_page": int(c.get("end_page") or int(c.get("start_page") or 1) + 8),
                            "status": "pending",
                        }
                    )
                for a in (parsed.get("atlas_20") or [])[:8]:
                    if isinstance(a, dict) and a.get("title"):
                        atlas_20.append(
                            {
                                "title": str(a["title"])[:100],
                                "summary": str(a.get("summary") or "")[:220],
                                "pages": str(a.get("pages") or ""),
                            }
                        )
                for r in (parsed.get("reference_70") or [])[:25]:
                    if isinstance(r, dict) and r.get("title"):
                        reference_70.append(
                            {
                                "title": str(r["title"])[:100],
                                "pages": str(r.get("pages") or ""),
                                "summary": str(r.get("summary") or "")[:180],
                            }
                        )
                if core_10:
                    engine = "gemini"

        if not core_10:
            for idx, ch in enumerate(priority_chs[:5], start=1):
                topics = ch.get("sample_topics") or []
                core_10.append(
                    {
                        "id": f"core_{idx}",
                        "title": f"Ch.{ch['number']}: {ch['title']}",
                        "pain_point": f"Hiểu tại sao kiến trúc/cơ chế trong {ch['title']} ra đời trước khi học thuộc chi tiết.",
                        "core_idea": ("Trọng tâm: " + " · ".join(topics[:3])) if topics else f"Tư duy cốt lõi của {ch['title']}.",
                        "interview_trap": topics[0] if topics else "Dễ nhầm định nghĩa học thuộc với cơ chế chạy thực tế.",
                        "pages": f"{ch['start_page']}–{ch['end_page']}",
                        "start_page": int(ch["start_page"]),
                        "end_page": int(ch["end_page"]),
                        "status": "pending",
                    }
                )
            for ch in priority_chs[:5]:
                topics = ch.get("sample_topics") or []
                atlas_20.append(
                    {
                        "title": f"Ch.{ch['number']} · {ch['title']}",
                        "summary": "; ".join(topics[:2]) if topics else f"Bản đồ khái niệm chính ({ch.get('page_count', 1)} trang).",
                        "pages": f"{ch['start_page']}–{ch['end_page']}",
                    }
                )
            for ch in secondary_chs:
                reference_70.append(
                    {
                        "title": f"Ch.{ch['number']}: {ch['title']}",
                        "pages": f"{ch['start_page']}–{ch['end_page']}",
                        "summary": (f"{ch.get('page_count', 1)} trang · " + "; ".join((ch.get("sample_topics") or [])[:2])).strip(" ·"),
                    }
                )

        return core_10, atlas_20, reference_70, engine

    @staticmethod
    def _build_stage_overview_markdown(
        structure: dict[str, Any],
        core_10: list[dict[str, Any]],
        atlas_20: list[dict[str, Any]],
        reference_70: list[dict[str, Any]],
        notebook_path: str,
    ) -> str:
        lines = [
            f"# Bản đồ 3 tầng: {structure.get('title')}",
            f"- Tổng cộng {structure.get('total_pages', 1)} trang — đã tách 10% Lõi bản chất lên trước, 70% chi tiết đưa vào Sổ tay `.md` để tra cứu.",
        ]
        if notebook_path:
            lines.append(f"- File sổ tay sống trên máy: `{Path(notebook_path).name}`")
        lines.extend(["", "## 1. Tầng Lõi (10% — Chỉ cần hiểu thật mấy cục này)"])
        for i, c in enumerate(core_10, start=1):
            lines.append(f"- **{i}. {c['title']}** (Tr. {c.get('pages', '?')}): {c.get('core_idea', '')}")
        if atlas_20:
            lines.extend(["", "## 2. Tầng Bản đồ kết nối (20%)"])
            for a in atlas_20[:6]:
                lines.append(f"- **{a['title']}** (Tr. {a.get('pages', '?')}): {a.get('summary', '')}")
        if reference_70:
            lines.extend(["", "## 3. Tầng Tra cứu (70% — Không cần ép nhớ)"])
            for r in reference_70[:12]:
                lines.append(f"- {r['title']} (Tr. {r.get('pages', '?')})")
        return "\n".join(lines) + "\n"

    def run_triage_sync(
        self,
        path_or_text: str | Path,
        *,
        title: str | None = None,
        use_llm: bool = True,
        auto_prefetch_first: bool = True,
    ) -> dict[str, Any]:
        self.bb.set_worker_status("triaging", job_label="Đang quét cấu trúc & phân 3 tầng tri thức…")
        structure = scan_document_structure(path_or_text, title=title)
        contract = self.bb.snapshot().get("learning_contract") or {}
        core_10, atlas_20, reference_70, engine = self._build_3tier_map(
            structure, contract=contract, use_llm=use_llm
        )

        self.bb.set_knowledge_map(
            title=structure["title"],
            source_path=structure["source_path"],
            total_pages=structure["total_pages"],
            core_10=core_10,
            atlas_20=atlas_20,
            reference_70=reference_70,
        )
        notebook_path = self.bb.sync_notebook_to_disk()
        overview_md = self._build_stage_overview_markdown(structure, core_10, atlas_20, reference_70, notebook_path)
        overview_doc = ingest_document(overview_md, title=structure["title"])
        self.bb.load_document(overview_doc, goal_mode=self.bb.snapshot().get("goal_mode", "deep_mastery"))

        summary = (
            f"Đã lọc xong '{structure['title']}' ({structure['total_pages']} trang): "
            f"{len(core_10)} trục lõi 10%, {len(reference_70)} mục tra cứu 70% đã ghi vào {Path(notebook_path).name if notebook_path else 'Sổ tay sống'}."
        )
        self.bb.set_worker_status("ready", job_label="")
        self.bb.push_ready_inbox(
            "triage_done",
            summary,
            detail={
                "core_count": len(core_10),
                "reference_count": len(reference_70),
                "notebook_path": notebook_path,
                "engine": engine,
            },
        )
        if self._on_milestone is not None:
            try:
                self._on_milestone("triage_done", summary, {"notebook_path": notebook_path, "core_count": len(core_10)})
            except Exception:
                pass

        # Automatically kick off Rolling Prefetch for Core Topic #1 in the background
        if auto_prefetch_first and core_10 and structure.get("source_path"):
            self.dispatch_prefetch_topic(core_10[0]["id"], use_llm=use_llm)

        return {
            "ok": True,
            "engine": engine,
            "total_pages": structure["total_pages"],
            "core_count": len(core_10),
            "reference_count": len(reference_70),
            "notebook_path": notebook_path,
        }

    def dispatch_triage(
        self,
        path_or_text: str | Path,
        *,
        title: str | None = None,
        use_llm: bool = True,
        auto_prefetch_first: bool = True,
    ) -> dict[str, Any]:
        """Fire-and-forget triage so DeepSeek stays completely unblocked to talk & check in."""
        job_id = f"triage_{uuid.uuid4().hex[:6]}"
        self.bb.set_worker_status("triaging", job_label="Đang đọc mục lục & dựng sổ tay .md nền…")

        def _worker() -> None:
            try:
                self.run_triage_sync(
                    path_or_text,
                    title=title,
                    use_llm=use_llm,
                    auto_prefetch_first=auto_prefetch_first,
                )
            except Exception as exc:
                self.bb.set_worker_status("error", job_label=f"Lỗi đọc tài liệu: {exc}")

        t = threading.Thread(target=_worker, daemon=True)
        with self._job_lock:
            self._active_threads = [x for x in self._active_threads if x.is_alive()]
            self._active_threads.append(t)
        t.start()
        return {
            "ok": True,
            "accepted": True,
            "job_id": job_id,
            "status": "triaging",
            "note": "Worker đang chạy nền — Eris có thể hỏi han mục tiêu và trò chuyện ngay không cần chờ.",
        }

    def run_prefetch_topic_sync(self, topic_id: str, *, use_llm: bool = True) -> dict[str, Any]:
        snap = self.bb.snapshot()
        kmap = snap.get("knowledge_map") or {}
        source_path = str(kmap.get("source_path") or "")
        target = next((c for c in (kmap.get("core_10") or []) if str(c.get("id")) == str(topic_id)), None)
        if not target:
            return {"ok": False, "error": "topic_not_found"}

        start_pg = int(target.get("start_page") or 1)
        end_pg = min(int(target.get("end_page") or start_pg + 8), start_pg + 10)
        excerpt = ""
        if source_path and Path(source_path).is_file():
            sliced = ingest_document(source_path, start_page=start_pg, end_page=end_pg, max_anchors=110)
            excerpt = "\n".join(f"[p.{a.page}] {a.text}" for a in sliced.anchors[:65])

        pain_point = str(target.get("pain_point") or "")
        core_idea = str(target.get("core_idea") or "")
        interview_trap = str(target.get("interview_trap") or "")
        example = ""

        if use_llm and excerpt:
            prompt = (
                "Bạn là Worker đọc trước chương tiếp theo cho gia sư Eris (Rolling Prefetch).\n"
                f"Chủ đề lõi: {target.get('title')} (Tr. {start_pg}-{end_pg}).\n"
                "Từ nội dung trích dưới đây, chắt lọc ngắn gọn để Eris giảng từ bản chất ('cơn đau -> lời giải'):\n"
                'Trả về DUY NHẤT JSON: {"pain_point":"...","core_idea":"...","real_example":"...","interview_trap":"..."}\n\n'
                f"{excerpt[:4200]}"
            )
            parsed = self._extract_json(self._call_gemini(prompt) or "")
            if parsed:
                pain_point = str(parsed.get("pain_point") or pain_point)[:280]
                core_idea = str(parsed.get("core_idea") or core_idea)[:340]
                example = str(parsed.get("real_example") or "")[:280]
                interview_trap = str(parsed.get("interview_trap") or interview_trap)[:240]
        elif excerpt and not example:
            lines = [ln for ln in excerpt.splitlines() if len(ln) > 35]
            example = lines[0][:240] if lines else ""

        payload = {
            "topic_id": topic_id,
            "title": target.get("title"),
            "pages": f"{start_pg}–{end_pg}",
            "pain_point": pain_point,
            "core_idea": core_idea,
            "real_example": example,
            "interview_trap": interview_trap,
        }
        self.bb.store_prefetched_topic(topic_id, payload)
        self.bb.update_core_topic(
            topic_id,
            pain_point=pain_point,
            core_idea=core_idea,
            interview_trap=interview_trap,
        )
        self.bb.push_ready_inbox(
            "prefetch_ready",
            f"Đã đọc sẵn trước cục '{target.get('title')}' (Tr. {start_pg}–{end_pg}) để chuyển nhịp không độ trễ.",
            detail={"topic_id": topic_id},
        )
        return {"ok": True, **payload}

    def dispatch_prefetch_topic(self, topic_id: str, *, use_llm: bool = True) -> dict[str, Any]:
        """Silently prefetch a core topic in background while Eris & user talk."""
        def _worker() -> None:
            try:
                self.run_prefetch_topic_sync(topic_id, use_llm=use_llm)
            except Exception:
                pass

        t = threading.Thread(target=_worker, daemon=True)
        with self._job_lock:
            self._active_threads = [x for x in self._active_threads if x.is_alive()]
            self._active_threads.append(t)
        t.start()
        return {"ok": True, "accepted": True, "topic_id": topic_id}

    def mark_topic_and_prefetch_next(
        self,
        topic_id: str,
        *,
        status: str = "discussing",
        user_own_words: str | None = None,
        use_llm: bool = True,
    ) -> dict[str, Any]:
        """Update current topic status/notes and automatically prefetch the next pending core topic."""
        self.bb.update_core_topic(topic_id, status=status, user_own_words=user_own_words)
        snap = self.bb.snapshot()
        core = (snap.get("knowledge_map") or {}).get("core_10") or []
        prefetched = snap.get("prefetched_topics") or {}
        next_prefetched = ""
        found_current = False
        for item in core:
            cid = str(item.get("id") or "")
            if cid == str(topic_id):
                found_current = True
                continue
            if found_current and item.get("status") != "understood" and cid not in prefetched:
                self.dispatch_prefetch_topic(cid, use_llm=use_llm)
                next_prefetched = cid
                break
        return {"ok": True, "topic_id": topic_id, "status": status, "auto_prefetched_next": next_prefetched}
