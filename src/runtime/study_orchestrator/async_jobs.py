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
from .study_context import StudyContext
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
        self._preparing: set[tuple] = set()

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
        save_notebook: bool = False,
        expected_path: str = "",
    ) -> dict[str, Any]:
        self.bb.set_worker_status("triaging", job_label="Đang đọc mục lục sách…")
        structure = scan_document_structure(path_or_text, title=title)
        contract = self.bb.snapshot().get("learning_contract") or {}
        core_10, atlas_20, reference_70, engine = self._build_3tier_map(
            structure, contract=contract, use_llm=use_llm
        )

        if expected_path and self.bb.snapshot()["pdf_view"].get("path") != expected_path:
            return {"ok": False, "error": "stale_document"}
        self.bb.set_knowledge_map(
            title=structure["title"],
            source_path=structure["source_path"],
            total_pages=structure["total_pages"],
            core_10=core_10,
            atlas_20=atlas_20,
            reference_70=reference_70,
        )
        # If this is a real PDF file, wire chapters & total_pages into Focus Desk without clobbering an explicit page/highlight!
        src_path = str(structure.get("source_path") or "")
        if src_path and src_path.lower().endswith(".pdf") and Path(src_path).is_file():
            cur_pv = self.bb.snapshot().get("pdf_view") or {}
            keep_page = int(cur_pv.get("page") or 0) if cur_pv.get("path") == src_path and int(cur_pv.get("page") or 0) > 1 else None
            first_pg = keep_page or (int(core_10[0].get("start_page") or 1) if core_10 else 1)
            self.bb.set_pdf_view(
                path=src_path,
                page=first_pg,
                total_pages=int(structure.get("total_pages") or 1),
                chapters=list(structure.get("chapters") or []),
                activate_tab=False,
            )

        # Earned Notebook: only write `.md` on disk if user has negotiated/learned or caller explicitly asks
        notebook_path = self.bb.sync_notebook_to_disk(force=save_notebook)
        overview_md = self._build_stage_overview_markdown(structure, core_10, atlas_20, reference_70, notebook_path)
        overview_doc = ingest_document(overview_md, title=structure["title"])
        self.bb.load_document(overview_doc, goal_mode=self.bb.snapshot().get("goal_mode", "deep_mastery"))

        summary = (
            f"Đã quét xong '{structure['title']}' ({structure['total_pages']} trang): "
            f"{len(core_10)} trục lõi sẵn sàng (bắt đầu từ Tr.{core_10[0].get('start_page', 1) if core_10 else 1})."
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
        expected_path = self.bb.snapshot()["pdf_view"].get("path", "")
        self.bb.set_worker_status("triaging", job_label="Đang đọc mục lục & dựng sổ tay .md nền…")

        def _worker() -> None:
            try:
                self.run_triage_sync(
                    path_or_text,
                    title=title,
                    use_llm=use_llm,
                    auto_prefetch_first=auto_prefetch_first,
                    expected_path=expected_path,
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
        if (self.bb.snapshot().get("knowledge_map") or {}).get("source_path") != kmap.get("source_path"):
            return {"ok": False, "error": "stale_document"}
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

    def prepare_lesson(self, *, use_llm: bool) -> None:
        """One background job per chapter. Reuse the current worker and never block speech."""
        ctx = StudyContext(self.bb.snapshot())
        chapter = ctx.chapter
        if not chapter or ctx.skeleton or ctx.snap.get("worker_status") in {"triaging", "scouting"}:
            return
        path = ctx.pdf["path"]
        key = (path, chapter["start_page"], chapter["end_page"])
        with self._job_lock:
            if key in self._preparing:
                return
            self._preparing.add(key)

        def prepare() -> None:
            try:
                if self.bb.snapshot()["pdf_view"]["path"] != path:
                    return
                self.run_scout_sync(start_page=key[1], end_page=key[2], use_llm=use_llm)
                snap = self.bb.snapshot()
                if snap["pdf_view"]["path"] != path:
                    return
                topics = (snap.get("knowledge_map") or {}).get("core_10") or []
                for item in topics:
                    if int(item.get("start_page") or 0) > key[2]:
                        if item["id"] not in snap["prefetched_topics"]:
                            self.run_prefetch_topic_sync(item["id"], use_llm=use_llm)
                        break
            except Exception as exc:
                self.bb.set_worker_status("error", job_label=f"Lỗi chuẩn bị bài: {exc}")
            finally:
                with self._job_lock:
                    self._preparing.discard(key)

        thread = threading.Thread(target=prepare, name="eris-prepare-lesson", daemon=True)
        with self._job_lock:
            self._active_threads = [t for t in self._active_threads if t.is_alive()] + [thread]
        thread.start()

    def run_scout_sync(
        self,
        *,
        scope: str = "",
        start_page: int | None = None,
        end_page: int | None = None,
        angle: str = "",
        use_llm: bool = True,
    ) -> dict[str, Any]:
        """Silently scout a section/chapter/range into a private 3-5 stop skeleton for Eris."""
        snap = self.bb.snapshot()
        pv = snap.get("pdf_view") or {}
        src_path = str(pv.get("path") or (snap.get("knowledge_map") or {}).get("source_path") or "")
        total_pages = int(pv.get("total_pages") or (snap.get("knowledge_map") or {}).get("total_pages") or 0)
        cur_page = StudyContext(snap).page
        chapters = list(pv.get("chapters") or [])

        # Auto-resolve start/end page from matching chapter or current chapter if omitted
        resolved_scope = str(scope or "").strip()
        s_pg = int(start_page) if start_page else 0
        e_pg = int(end_page) if end_page else 0
        if not s_pg or not e_pg:
            matched_ch = None
            if resolved_scope and chapters:
                low_scope = resolved_scope.lower()
                matched_ch = next(
                    (
                        c for c in chapters
                        if low_scope in str(c.get("title") or "").lower()
                        or f"ch.{c.get('number')}" in low_scope
                        or f"chapter {c.get('number')}" in low_scope
                        or f"chương {c.get('number')}" in low_scope
                    ),
                    None,
                )
            if matched_ch is None and chapters:
                matched_ch = next(
                    (c for c in chapters if int(c.get("start_page") or 0) <= cur_page <= int(c.get("end_page") or 0)),
                    None,
                )
            if matched_ch is not None:
                s_pg = s_pg or int(matched_ch.get("start_page") or cur_page)
                e_pg = e_pg or int(matched_ch.get("end_page") or (s_pg + 15))
                if not resolved_scope:
                    resolved_scope = f"Ch.{matched_ch.get('number')} {matched_ch.get('title')}"
            else:
                s_pg = s_pg or cur_page
                e_pg = e_pg or min(total_pages or (s_pg + 15), s_pg + 15)
                if not resolved_scope:
                    resolved_scope = f"Trang {s_pg}–{e_pg}"

        e_pg = min(max(s_pg, e_pg), s_pg + 35)
        if total_pages > 0:
            s_pg = max(1, min(s_pg, total_pages))
            e_pg = max(s_pg, min(e_pg, total_pages))

        self.bb.set_worker_status("scouting", job_label=f"Đang dò khung xương {resolved_scope}…")

        # Extract compact per-page headings/opening lines from PDF (fast, <80ms)
        page_snippets: list[str] = []
        fallback_stops: list[dict[str, Any]] = []
        if src_path and Path(src_path).is_file():
            try:
                doc = ingest_document(src_path, start_page=s_pg, end_page=e_pg)
                by_page: dict[int, list[str]] = {}
                for a in doc.anchors:
                    txt = re.sub(r"\s+", " ", a.text).strip()
                    if not txt:
                        continue
                    by_page.setdefault(a.page, []).append(txt)
                for page_no, lines in by_page.items():
                    # Prefer a complete question or subsection over a stray line mid-paragraph.
                    question = re.search(
                        r"\b(?:what|how|why|which|when|where|can|does|is|tại sao|vì sao|nêu|hãy)\b[^.?!]{6,130}\?",
                        " ".join(lines), re.IGNORECASE,
                    )
                    title = question.group() if question else next(
                        (line.split(":")[0] for line in lines if 5 <= line.find(":") <= 55), ""
                    )
                    page_snippets.append(f"Tr.{page_no}: {title} {' '.join(lines)[:120]}")
                    if title and len(fallback_stops) < 5:
                        fallback_stops.append({"page": page_no, "title": title[:85], "gist": ""})
            except Exception:
                pass

        stops: list[dict[str, Any]] = []
        skip_notes = ""
        engine = "deterministic"
        if use_llm and page_snippets:
            contract = snap.get("learning_contract") or {}
            prompt = (
                "Bạn là trinh sát chạy ngầm cho gia sư Eris. "
                f"Hãy lập KHUNG XƯƠNG RIÊNG (chỉ để Eris đọc và tự bàn với người học, không hiện lên UI) cho phần: {resolved_scope} (Tr.{s_pg}–{e_pg}).\n"
                f"Góc nhìn / mục tiêu: {angle or contract.get('purpose') or 'hiểu bản chất nhanh, bỏ râu ria'}.\n"
                "Trả về DUY NHẤT JSON hợp lệ:\n"
                '{"stops":[{"page":173,"title":"Tên ý trụ cột","gist":"1 câu siêu ngắn bản chất"}],"skip_notes":"1 câu ngắn chỉ rõ đoạn/trang nào lặp hoặc râu ria có thể bỏ qua"}\n'
                "Chỉ chọn 3–5 mốc quan trọng nhất, đúng số trang có thật trong dữ liệu dưới đây:\n\n"
                + "\n".join(page_snippets[:28])[:4500]
            )
            parsed = self._extract_json(self._call_gemini(prompt) or "")
            if parsed and isinstance(parsed.get("stops"), list) and parsed["stops"]:
                stops = parsed["stops"][:5]
                skip_notes = str(parsed.get("skip_notes") or "")[:200]
                engine = "gemini"

        stops = [s for s in stops if isinstance(s, dict) and str(s.get("page")).isdigit()
                 and s_pg <= int(s["page"]) <= e_pg and s.get("title")]
        if not stops:
            stops = fallback_stops[:5] or [{"page": s_pg, "title": resolved_scope, "gist": f"Bắt đầu từ trang {s_pg}."}]
            skip_notes = f"Ưu tiên nắm {len(stops)} mốc chính trong Tr.{s_pg}–{e_pg}, lướt qua các câu hỏi lặp."

        current = StudyContext(self.bb.snapshot())
        if current.pdf.get("path") != pv.get("path"):
            return {"ok": False, "error": "stale_document"}
        stops.sort(key=lambda s: int(s["page"]))
        self.bb.set_skeleton(
            scope=resolved_scope,
            start_page=s_pg,
            end_page=e_pg,
            angle=angle,
            stops=stops,
            skip_notes=skip_notes,
            engine=engine,
        )
        self.bb.set_worker_status("ready", job_label="")
        stop_preview = " · ".join(f"{s.get('title', '')[:32]} (Tr.{s.get('page', s_pg)})" for s in stops[:4])
        self.bb.push_ready_inbox(
            "skeleton_ready",
            f"Khung xương '{resolved_scope}' đã sẵn sàng ({len(stops)} mốc): {stop_preview}.",
            detail={"scope": resolved_scope, "start_page": s_pg, "end_page": e_pg, "engine": engine},
        )
        return {"ok": True, "scope": resolved_scope, "start_page": s_pg, "end_page": e_pg, "stops": stops, "skip_notes": skip_notes, "engine": engine}

    def dispatch_scout(
        self,
        *,
        scope: str = "",
        start_page: int | None = None,
        end_page: int | None = None,
        angle: str = "",
        use_llm: bool = True,
    ) -> dict[str, Any]:
        """Non-blocking (<5ms) on-demand Gemini scout for any chapter/range/angle."""
        job_id = f"scout_{uuid.uuid4().hex[:8]}"

        def _worker() -> None:
            try:
                self.run_scout_sync(
                    scope=scope,
                    start_page=start_page,
                    end_page=end_page,
                    angle=angle,
                    use_llm=use_llm,
                )
            except Exception:
                self.bb.set_worker_status("ready", job_label="")

        t = threading.Thread(target=_worker, name=f"eris-{job_id}", daemon=True)
        with self._job_lock:
            self._active_threads = [x for x in self._active_threads if x.is_alive()]
            self._active_threads.append(t)
        t.start()
        return {"ok": True, "accepted": True, "job_id": job_id, "scope": scope}
