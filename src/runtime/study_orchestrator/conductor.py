# -*- coding: utf-8 -*-
"""Fast-Loop Study Conductor — produces a structured pedagogical brief for DeepSeek Voice.

DeepSeek never blocks on or ingests raw 400-page PDFs. Instead it reads this tiny structured brief
from the Shared Blackboard so Eris knows:
- Current `learning_contract` (user's real goal, deadline, prior level, energy)
- Whether the background Worker is still spinning OR has dropped fresh findings in `ready_inbox`
- The 3-tier knowledge map (10% Core mental models vs 70% Lookup already tucked into `notebook.md`)
- Which line is spotlighted on screen and what the user just clicked / felt
- Prefetched data for the next core topic (0ms latency when moving forward)
"""
from __future__ import annotations

import json
from typing import Any

from .blackboard import StudyBlackboard
from .study_context import StudyContext


def encode_voice_brief(brief: dict[str, Any]) -> str:
    """Keep the prompt valid JSON. Fit individual fields, never slice the serialized object."""
    budget = 5900  # Also fits ToolRegistry.execute (6,000 characters).

    def encode(obj: Any) -> str:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

    def fits(obj: Any) -> bool:
        return len(encode(obj).encode("utf-8")) <= budget

    if fits(brief):
        return encode(brief)

    def compact(value: Any, limit: int) -> Any:
        if isinstance(value, str):
            return value[:limit]
        if isinstance(value, list):
            return [compact(item, limit) for item in value[:7]]
        if isinstance(value, dict):
            return {k: compact(v, limit) for k, v in value.items()}
        return value

    # Reserve space for evidence, teaching instructions and all five scout stops before metadata.
    result: dict[str, Any] = {}
    for limit in (160, 80, 40):
        view = compact(brief.get("user_viewing") or {}, limit)
        view["page_text"] = str(brief.get("user_viewing", {}).get("page_text", ""))[:limit * 4]
        result = {
            "user_viewing": view,
            "lesson": compact(brief.get("lesson"), limit),
            "contract": compact(brief.get("contract"), limit),
            "directive": str(brief.get("directive", ""))[:limit * 3],
            "active_skeleton": compact(brief.get("active_skeleton"), limit),
            "reading_state": brief.get("reading_state"),
        }
        if brief.get("lesson"):
            result["lesson"]["token"] = brief["lesson"]["token"]
        if fits(result):
            break
    if not fits(result):
        return encode({"user_viewing": {"page": view.get("page")}, "directive": "Kiểm tra lại trang trước khi giảng."})
    for key in ("active_drill", "skip_guidance", "active_prefetch", "unresolved_gaps", "progress",
                "core_10_roadmap", "ready_inbox", "worker_status", "step", "active_anchor", *brief):
        if key in brief and key not in result:
            candidate = {**result, key: compact(brief[key], 160)}
            if fits(candidate):
                result = candidate
    return encode(result)


class StudyConductor:
    def __init__(self, blackboard: StudyBlackboard) -> None:
        self.bb = blackboard

    def build_voice_brief(self) -> dict[str, Any]:
        snap = self.bb.snapshot()
        doc = snap.get("document") or {}
        kmap = snap.get("knowledge_map") or {}
        contract = snap.get("learning_contract") or {}
        active_id = str(snap.get("active_anchor_id") or "")
        anchor = next((x for x in doc.get("anchors", []) if x.get("anchor_id") == active_id), None)
        focus = snap.get("user_focus") or {}
        focus_id = str(focus.get("anchor_id") or "")
        focus_status = str(focus.get("status") or "unseen")
        context = StudyContext(snap)
        pdf_v = context.pdf
        step = str(snap.get("step") or "diagnose")
        goal_mode = str(snap.get("goal_mode") or "deep_mastery")
        worker_status = str(snap.get("worker_status") or "idle")
        unconsumed_inbox = [x for x in (snap.get("ready_inbox") or []) if not x.get("consumed")]

        # Determine exact situational reading_state & natural pedagogical directive (never robotic if/else!)
        if worker_status in {"triaging", "fetching_sources", "synthesizing"} and not contract.get("negotiated"):
            reading_state = "worker_spinning_negotiate"
            directive = (
                "Worker đang lọc tài liệu ở hậu trường (bạn KHÔNG bị chặn!). "
                "Hãy trò chuyện tự nhiên, hạ nhiệt nếu user thấy ngợp, và hỏi thật 2 ý để chốt Hợp đồng học: "
                "(1) học để thi/phỏng vấn gấp hay hiểu dần? (2) hiện đã biết nền tới đâu rồi?"
            )
        elif unconsumed_inbox:
            reading_state = "worker_milestone_ready"
            latest = unconsumed_inbox[-1]
            directive = (
                f"Worker hậu trường vừa xong mốc mới: {latest.get('summary')}. "
                "Lồng tự nhiên vào câu nói (không cắt ngang), báo gọn rằng phần tra cứu 70% đã gom vào file .md, "
                "và hỏi xem user muốn bắt đầu từ cục lõi nào trước."
            )
        elif not doc and not kmap.get("core_10"):
            reading_state = "no_document"
            directive = "Chưa có tài liệu trên Stage. Hỏi han tự nhiên về mục tiêu học và tài liệu cần xem."
        elif step == "drill" and snap.get("active_drill"):
            drill = snap["active_drill"]
            if drill.get("evaluation"):
                reading_state = "drill_graded"
                directive = (
                    f"Bài ráp tay đã được chấm ({drill['evaluation']['score']}/{drill['evaluation']['max_score']}). "
                    "Nhận xét chân thật, chỉ rõ chỗ thiếu bản chất và xác nhận đã cập nhật vào Sổ tay sống .md."
                )
            elif drill.get("user_answer"):
                reading_state = "drill_answered"
                directive = "Người học vừa nộp bài ráp tay. Nhận xét ngắn gọn trong lúc Worker chấm chi tiết."
            else:
                reading_state = "waiting_drill_answer"
                directive = "Đang có câu hỏi thử sức trên Stage. Khích lệ nhẹ nhàng, không thúc ép."
        elif focus_status == "confused":
            reading_state = "user_confused"
            directive = (
                f"Người học vừa bấm KHÓ HIỂU ở dòng {focus_id or active_id}. "
                "Đừng lặp lại định nghĩa sách giáo khoa — giải thích bằng 'cơn đau thực tế → lời giải' thật gần gũi."
            )
        elif active_id and focus_id and focus_id != active_id:
            reading_state = "looking_wrong_line"
            directive = (
                "Người học vừa chạm vào một mục khác trên bảng (TUYỆT ĐỐI không đọc mã p1_l... ra miệng!). "
                "Cứ nói chuyện theo đúng trang PDF/nội dung họ đang xem."
            )
        elif active_id and active_id not in (snap.get("read_anchors") or []) and focus_status != "read":
            reading_state = "not_read_yet"
            directive = (
                "Nếu đang giảng sách PDF, dùng `stage_cues` với `op=\"open_pdf\"` hoặc `op=\"highlight\"` (page + quote thật trong sách) "
                "hoặc `op=\"concept\"` để lật bảng kiến thức nền, KHÔNG nhắc mã p1_l... ra miệng."
            )
        else:
            reading_state = "read_confirmed"
            directive = (
                "Người học đã nắm nhịp hiện tại. Chốt gọn bản chất trong 2 câu, ghi nhận cách hiểu của họ vào sổ tay .md "
                "nếu đáng lưu, rồi hỏi nhẹ xem họ muốn đào sâu hơn hay sang cục lõi kế tiếp."
            )

        read_set = set(snap.get("read_anchors") or [])
        core_summary = [
            {
                "id": c.get("id"),
                "title": str(c.get("title") or "")[:65],
                "pages": c.get("pages", ""),
                "status": c.get("status", "pending"),
            }
            for c in (kmap.get("core_10") or [])[:6]
        ]

        prefetched_keys = list((snap.get("prefetched_topics") or {}).keys())[-4:]
        # Include snippet of the most relevant prefetched topic if one is marked discussing/pending
        active_prefetch = None
        candidates = sorted(kmap.get("core_10") or [], key=lambda t: (
            not (int(t.get("start_page") or 0) <= context.page <= int(t.get("end_page") or 0)),
            int(t.get("start_page") or 0) < context.page,
        ))
        for c in candidates:
            cid = str(c.get("id") or "")
            if cid in (snap.get("prefetched_topics") or {}) and c.get("status") != "understood":
                pf = snap["prefetched_topics"][cid]
                active_prefetch = {
                    "topic_id": cid,
                    "pain_point": str(pf.get("pain_point") or "")[:160],
                    "core_idea": str(pf.get("core_idea") or "")[:180],
                    "example": str(pf.get("real_example") or "")[:220],
                    "trap": str(pf.get("interview_trap") or "")[:140],
                }
                break

        cur_page = context.page
        chapters = list(pdf_v.get("chapters") or [])
        cur_chapter = context.chapter
        core_list = list(kmap.get("core_10") or [])
        cur_is_core = any(
            int(c.get("start_page") or 0) <= cur_page <= int(c.get("end_page") or 0)
            for c in core_list
        )
        next_core = next(
            (
                {"id": c.get("id"), "title": c.get("title"), "start_page": int(c.get("start_page") or 1)}
                for c in core_list
                if int(c.get("start_page") or 0) > cur_page and c.get("status") != "understood"
            ),
            None,
        )
        skip_guidance = {
            "current_chapter": (
                f"Ch.{cur_chapter['number']} {cur_chapter['title']} (Tr.{cur_chapter['start_page']}-{cur_chapter['end_page']})"
                if cur_chapter
                else ""
            ),
            "total_chapters": len(chapters),
            "is_core_chapter": cur_is_core,
            "next_core_chapter": next_core,
        }

        if pdf_v.get("path") and step == "drill" and snap.get("active_drill"):
            reading_state = "waiting_drill_answer"
            directive = "Đối chiếu câu trả lời với bài tập và tiêu chí. Ghi nhận bằng chứng, giải thích phần còn thiếu."
        elif pdf_v.get("path"):
            reading_state = "reading_pdf"
            directive = ("Ưu tiên yêu cầu mới và chữ trên trang. Dùng ví dụ theo trình độ, kiểm tra bằng câu hỏi "
                         "vận dụng khi phù hợp. Đọc phần chuẩn bị của Worker thầm, không đọc mã nội bộ.")
        brief: dict[str, Any] = {
            "session_id": snap.get("session_id"),
            "epoch": snap.get("epoch"),
            "goal_mode": goal_mode,
            "step": step,
            "worker_status": worker_status,
            "worker_job": snap.get("worker_job_label", ""),
            "doc_title": str(kmap.get("title") or doc.get("title") or ""),
            "total_pages": int(kmap.get("total_pages") or doc.get("total_pages") or 0),
            "notebook_path": str(snap.get("notebook_path") or ""),
            "active_tab": str(snap.get("active_tab") or "pdf"),
            "user_viewing": context.viewing(),
            "lesson": context.lesson() if pdf_v.get("path") else {},
            "contract": contract,
            "core_10_roadmap": core_summary,
            "skip_guidance": skip_guidance,
            "reference_70_count": len(kmap.get("reference_70") or []),
            "prefetched_ready": prefetched_keys,
            "ready_inbox": [{"kind": x.get("kind"), "summary": x.get("summary")} for x in unconsumed_inbox[-2:]],
            "progress": f"{len(read_set)}/{doc.get('anchor_count', 0)}",
            "active_anchor": {
                "id": active_id,
                "page": anchor.get("page") if anchor else 0,
                "section": anchor.get("section") if anchor else "",
                "text": str(anchor.get("text") or "")[:240] if anchor else "",
            },
            "reading_state": reading_state,
            "directive": directive,
            "unresolved_gaps": [
                {"topic": g.get("topic"), "mistake": g.get("mistake")}
                for g in (snap.get("knowledge_gaps") or [])
                if not g.get("resolved")
            ][-3:],
            "live_notes_count": len(snap.get("live_notes") or []),
        }
        if active_prefetch:
            brief["active_prefetch"] = active_prefetch
        if context.skeleton:
            sk = context.skeleton
            brief["active_skeleton"] = {
                "scope": str(sk.get("scope") or "")[:70],
                "pages": f"{sk.get('start_page', 1)}-{sk.get('end_page', 1)}",
                "stops": [
                    {"p": s.get("page"), "t": str(s.get("title") or "")[:55], "g": str(s.get("gist") or "")[:90]}
                    for s in (sk.get("stops") or [])[:5]
                ],
                "skip": str(sk.get("skip_notes") or "")[:140],
            }
        if snap.get("active_drill"):
            d = snap["active_drill"]
            brief["active_drill"] = {
                "question": str(d.get("question") or "")[:180],
                "rubric": [str(x)[:80] for x in d.get("rubric", [])[:5]],
                "user_answer": str(d.get("user_answer") or "")[:200],
                "evaluation": d.get("evaluation"),
            }

        # The MCP contract remains structured. Apply the prompt budget only at the model boundary.
        return brief
