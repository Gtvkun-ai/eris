# -*- coding: utf-8 -*-
"""Fast-Loop Study Conductor — produces a compact (<2.5 KB) pedagogical brief for DeepSeek Voice.

DeepSeek never ingests raw 75-page PDFs. Instead it reads this tiny structured brief from
the Shared Blackboard so Eris knows:
- Which exact line is spotlighted on screen right now
- Whether the user has actually read/clicked that line or is looking elsewhere
- What pedagogical move to speak next (remind to read / explain / drill / fix gap)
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
        active_id = str(snap.get("active_anchor_id") or "")
        anchor = self.bb.get_anchor(active_id) if active_id else None
        focus = snap.get("user_focus") or {}
        focus_id = str(focus.get("anchor_id") or "")
        focus_status = str(focus.get("status") or "unseen")
        step = str(snap.get("step") or "diagnose")
        goal_mode = str(snap.get("goal_mode") or "exam_cram")

        # Determine exact reading verification & next pedagogical directive
        if not doc:
            reading_state = "no_document"
            directive = "Chưa có tài liệu trên Stage. Hỏi người học mục tiêu (thi gấp hay hiểu sâu) và nạp tài liệu."
        elif step == "drill" and snap.get("active_drill"):
            drill = snap["active_drill"]
            if drill.get("evaluation"):
                reading_state = "drill_graded"
                directive = (
                    f"Bài ráp tay đã được chấm ({drill['evaluation']['score']}/{drill['evaluation']['max_score']}). "
                    "Đọc nhận xét ngắn gọn, chỉ rõ chỗ bị trừ điểm và xác nhận đã vá vào Sổ tay sống."
                )
            elif drill.get("user_answer"):
                reading_state = "drill_answered"
                directive = "Người học vừa nộp bài ráp tay. Đợi Worker chấm hoặc nhận xét nhanh ngay lập tức."
            else:
                reading_state = "waiting_drill_answer"
                directive = "Đang chờ người học trả lời bài ráp tay trên Stage. Giữ giọng khích lệ ngắn gọn."
        elif focus_status == "confused":
            reading_state = "user_confused"
            directive = (
                f"Người học vừa đánh dấu KHÓ HIỂU ở dòng {focus_id or active_id}. "
                "Giải thích lại cực ngắn bằng ví dụ đời thường, không đọc nguyên văn lý thuyết."
            )
        elif active_id and focus_id and focus_id != active_id:
            reading_state = "looking_wrong_line"
            directive = (
                f"Người học đang nhìn vào dòng {focus_id} thay vì dòng đang spotlight {active_id}. "
                "Nhắc nhẹ họ nhìn đúng dòng đang phát sáng trên bảng."
            )
        elif active_id and active_id not in (snap.get("read_anchors") or []) and focus_status != "read":
            reading_state = "not_read_yet"
            directive = (
                f"Người học CHƯA xác nhận đã đọc dòng {active_id}. "
                "Ép nhẹ họ đọc lướt đúng dòng đang sáng rồi bấm 'Đã đọc' trước khi giảng tiếp."
            )
        else:
            reading_state = "read_confirmed"
            if goal_mode == "exam_cram":
                directive = (
                    "Người học đã đọc xong dòng này. Chốt nhanh 1 quy tắc ăn điểm trong 2 câu "
                    "rồi lập tức gọi bài ráp tay (drill) để kiểm chứng."
                )
            else:
                directive = (
                    "Người học đã đọc xong dòng này. Giảng bản chất ngắn gọn trong 2-3 câu "
                    "và hỏi 1 câu gợi mở Socratic."
                )

        # Find next unread planned anchor
        read_set = set(snap.get("read_anchors") or [])
        next_plan = next(
            (item for item in (snap.get("study_plan") or []) if item.get("anchor_id") not in read_set and item.get("anchor_id") != active_id),
            None,
        )

        brief: dict[str, Any] = {
            "session_id": snap.get("session_id"),
            "epoch": snap.get("epoch"),
            "goal_mode": goal_mode,
            "step": step,
            "worker_status": snap.get("worker_status"),
            "doc_title": str(doc.get("title") or ""),
            "progress": f"{len(read_set)}/{doc.get('anchor_count', 0)}",
            "active_anchor": {
                "id": active_id,
                "page": anchor.get("page") if anchor else 0,
                "section": anchor.get("section") if anchor else "",
                "text": str(anchor.get("text") or "")[:280] if anchor else "",
            },
            "reading_state": reading_state,
            "directive": directive,
            "unresolved_gaps": [
                {"topic": g.get("topic"), "mistake": g.get("mistake")}
                for g in (snap.get("knowledge_gaps") or [])
                if not g.get("resolved")
            ][-3:],
            "live_notes_count": len(snap.get("live_notes") or []),
            "next_planned_anchor": next_plan,
        }
        if snap.get("active_drill"):
            d = snap["active_drill"]
            brief["active_drill"] = {
                "question": str(d.get("question") or "")[:220],
                "user_answer": str(d.get("user_answer") or "")[:260],
                "evaluation": d.get("evaluation"),
            }
        # Guarantee payload stays well under 2.5 KB for safe DeepSeek 5103 calls
        serialized = json.dumps(brief, ensure_ascii=False)
        if len(serialized.encode("utf-8")) > 2400:
            brief["active_anchor"]["text"] = brief["active_anchor"]["text"][:140]
        return brief
