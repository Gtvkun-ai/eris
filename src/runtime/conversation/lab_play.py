"""Translate conversational play choices into existing, ordered Focus Desk cues."""
from __future__ import annotations

import time
from typing import Any

from runtime.lab_world import MODES


# Each opening leaves something for the other player to do.
OPENINGS = {
    "bridge": (
        "chủ dồn tải cho cầu gãy trước khi 8 thùng trụ 3 giây, em dời thùng ra mép để cứu",
        {"action": "place", "target": "crate_3", "x": 208, "y": -40},
    ),
    "collision": (
        "em cho xe nhẹ đâm xe nặng gấp ba, chủ thử đổi hai xe về cùng khối lượng",
        {"action": "heavy"}, {"action": "launch"},
    ),
    "wrecking_ball": (
        "em chỉ quả tạ, chủ kéo sang trái rồi thả để đánh lệch 12 viên gạch",
        {"action": "point", "target": "ball"},
    ),
    "orbit": (
        "em chỉ vệ tinh, chủ thử tắt lực hút xem nó bay về đâu",
        {"action": "point", "target": "satellite"},
    ),
}


class LabPlay:
    """One short-lived invitation, scoped to the next reply to Eris."""

    def __init__(self) -> None:
        self.last = ""
        self.offer = ""
        self.expires = 0.0
        self.enabled = False
        self.active = ""

    def waiting(self) -> bool:
        return not self.active and bool(self.offer) and time.monotonic() < self.expires

    def choice(self) -> str:
        if self.waiting():
            return self.offer
        previous = self.active or self.last
        scenes = tuple(OPENINGS)
        return scenes[(scenes.index(previous) + 1) % len(scenes)] if previous in scenes else scenes[0]

    def prompt(self) -> str:
        if not self.enabled:
            return ""
        scene = self.choice()
        if self.active:
            return (
                f"Đang chơi {self.active}. Khi chủ muốn nghịch tiếp, tự làm một nước bằng op=lab trong cảnh này. "
                f'Chỉ khi chủ muốn đổi trò mới dùng {{"op":"play"}} để chuyển sang {scene}.'
            )
        if self.waiting():
            return (
                f'[LỜI RỦ ĐANG CHỜ] Em vừa rủ chơi {scene}. Khi chủ nhận lời dù rất ngắn, '
                'trả kind=move với stage_cues=[{"op":"play"}] ngay, khỏi hỏi lại. '
                'Nếu chủ từ chối, hỏi thêm hoặc đổi ý thì trả lời theo ý họ, bỏ qua trò này.'
            )
        return (
            f'[RỦ CHƠI] Trò gợi ý là {scene}, {OPENINGS[scene][0]}. '
            'Khi chủ rủ chơi, muốn nghịch gì đó hoặc giao em chọn trò, tự chọn và bắt đầu ngay '
            'bằng kind=move với stage_cues=[{"op":"play"}]. Nói ngắn gọn nước đi của em và chừa một việc cho chủ. '
            'Khi chỉ than chán hoặc đang nghỉ và hợp ngữ cảnh, em có thể rủ bằng một câu cụ thể '
            'kèm stage_cues=[{"op":"invite"}], after=wait_user. Không tự mở vì tín hiệu nền. '
            'Đừng chen vào lúc chủ đang tập trung, cần tâm sự, từ chối hoặc đã có việc khác. '
            'Có thể thêm scene nếu ngữ cảnh gợi ra trò khác. Không đọc menu, tên lệnh hay yêu cầu chủ chọn mô phỏng.'
        )

    def resolve(self, cues: list[dict[str, Any]], *, reply: str, idle: bool, proactive: bool) -> tuple[list[dict], str]:
        """Root judges the conversation. A bare assent also works if the move omitted its cue."""
        scene = self.choice()
        pending = self.waiting()
        directive = next((c for c in cues if c.get("op") in ("play", "invite")), None)
        if not self.enabled:
            return cues, ""
        if directive is None and not proactive and pending and not cues:
            if reply.casefold().strip(" \n\t.!…") in {"ừ", "ờ", "ok", "oke", "được", "chơi", "chơi đi"}:
                directive = {"op": "play"}
        if directive is None:
            if idle:
                cues = [c for c in cues if c.get("op") != "lab" and not (
                    c.get("op") == "show" and c.get("scene") in tuple(OPENINGS)
                )]
            return cues, ""
        requested = directive.get("scene")
        if isinstance(requested, str) and requested in OPENINGS:
            scene = requested
        if directive["op"] == "invite":
            return [], scene if not self.active and (not proactive or idle) else ""
        mode = directive.get("mode")
        if not proactive and scene == self.active == "bridge" and mode in MODES:
            return [{"op": "lab", "action": mode}], ""
        if proactive or scene == self.active:
            return [], ""
        opening = [{"op": "show", "scene": scene}]
        if scene == "bridge":
            opening[0]["params"] = {"mode": mode if mode in MODES else "versus"}
        opening.extend({"op": "lab", **step} for step in OPENINGS[scene][1:])
        return opening, ""

    def remember(self, invitation: str, cues: list[dict[str, Any]]) -> None:
        self.offer = invitation
        self.expires = time.monotonic() + 120 if invitation else 0
        for cue in cues:
            if cue.get("op") == "show" and cue.get("scene") in tuple(OPENINGS):
                self.last = cue["scene"]
