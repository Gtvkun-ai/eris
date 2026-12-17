# -*- coding: utf-8 -*-
"""Fast-Loop Study Conductor — produces a compact (<2.4 KB) pedagogical brief for DeepSeek Voice.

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


class StudyConductor:
    def __init__(self, blackboard: StudyBlackboard) -> None:
        self.bb = blackboard

    def build_voice_brief(self) -> dict[str, Any]:
        snap = self.bb.snapshot()
        doc = snap.get("document") or {}
        kmap = snap.get("knowledge_map") or {}
        contract = snap.get("learning_contract") or {}
        active_id = str(snap.get("active_anchor_id") or "")
        anchor = self.bb.get_anchor(active_id) if active_id else None
        focus = snap.get("user_focus") or {}
        focus_id = str(focus.get("anchor_id") or "")
        focus_status = str(focus.get("status") or "unseen")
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
                f"Người học đang bấm xem dòng {focus_id} (khác dòng spotlight {active_id}). "
                "Hỏi xem họ có đang tò mò đoạn đó không để chiều theo mạch họ đang nhìn."
            )
        elif active_id and active_id not in (snap.get("read_anchors") or []) and focus_status != "read":
            reading_state = "not_read_yet"
            directive = (
                f"Dòng {active_id} đang bật sáng trên bảng. Nếu user lười đọc thì cứ tự kể gọn ý chính của dòng này "
                "bằng giọng nói tự nhiên thay vì bắt ép họ đọc chữ."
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
        for c in kmap.get("core_10") or []:
            cid = str(c.get("id") or "")
            if cid in (snap.get("prefetched_topics") or {}) and c.get("status") != "understood":
                pf = snap["prefetched_topics"][cid]
                active_prefetch = {
                    "topic_id": cid,
                    "pain_point": str(pf.get("pain_point") or "")[:160],
                    "core_idea": str(pf.get("core_idea") or "")[:180],
                    "trap": str(pf.get("interview_trap") or "")[:140],
                }
                break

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
            "contract": contract,
            "core_10_roadmap": core_summary,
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
        if snap.get("active_drill"):
            d = snap["active_drill"]
            brief["active_drill"] = {
                "question": str(d.get("question") or "")[:180],
                "user_answer": str(d.get("user_answer") or "")[:200],
                "evaluation": d.get("evaluation"),
            }

        # Guarantee compact payload (<2.5 KB) for safe DeepSeek 5103 calls
        serialized = json.dumps(brief, ensure_ascii=False)
        if len(serialized.encode("utf-8")) > 2450:
            brief["active_anchor"]["text"] = brief["active_anchor"]["text"][:100]
            brief["core_10_roadmap"] = brief["core_10_roadmap"][:4]
        return brief
