# -*- coding: utf-8 -*-
"""body_interaction.py — Tương tác vật lý đi qua tầng tâm lý nội tâm INFJ.

Thay vì gán câu thoại hay biểu cảm cứng cho từng nút bấm, mỗi hành động chạm
(pat_head, poke_cheek, hold_hand, tap_shoulder) được lọc qua state hiện hành
của ``ai_state_reducer`` (closeness, trust, suppressed_hurt, resentment,
irritation, jealous_activation) để xác định tư thế nội tâm (``inner_stance``),
đẩy phản xạ Live2D tức thì, và đưa tín hiệu ngữ cảnh vào luồng RootAgent duy nhất.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Mapping


VALID_BODY_ACTIONS: dict[str, str] = {
    "pat_head": "xoa đầu",
    "poke_cheek": "chọc má",
    "hold_hand": "chạm/nắm tay",
    "tap_shoulder": "vỗ vai",
    "adjust_hat": "chỉnh mũ phù thủy",
    "gentle_hug": "ôm nhẹ",
    "boundary_cross": "vượt ranh giới",
}


@dataclass(frozen=True, slots=True)
class BodyInteractionOutcome:
    action: str
    action_label: str
    inner_stance: str
    immediate_expression: str
    immediate_motion: str
    repeat_count: int
    prompt_cue: str


def _record_repeat(owner: Any, action: str, now: float, *, window_sec: float = 25.0) -> int:
    history = getattr(owner, "_body_interaction_history", None)
    if not isinstance(history, list):
        history = []
        setattr(owner, "_body_interaction_history", history)
    cutoff = now - window_sec
    history[:] = [(ts, act) for ts, act in history if ts >= cutoff]
    history.append((now, action))
    return sum(1 for _, act in history if act == action)


def _read_inner_metrics(owner: Any) -> dict[str, float]:
    metrics = {
        "closeness": 0.25,
        "trust": 0.40,
        "suppressed_hurt": 0.06,
        "resentment": 0.03,
        "irritation": 0.08,
        "jealous_activation": 0.08,
        "tenderness": 0.50,
    }
    reducer = getattr(owner, "ai_state_reducer", None)
    snapshot_fn = getattr(reducer, "snapshot", None)
    if not callable(snapshot_fn):
        return metrics
    try:
        state = snapshot_fn()
        mood = getattr(getattr(state, "personality", None), "mood", None)
        if isinstance(mood, Mapping):
            for key in ("suppressed_hurt", "irritation", "jealous_activation", "tenderness"):
                if key in mood:
                    metrics[key] = float(mood[key] or 0.0)
        rel = getattr(getattr(state, "identity", None), "relationship", None)
        if rel is not None:
            metrics["closeness"] = float(getattr(rel, "closeness", metrics["closeness"]) or 0.0)
            metrics["trust"] = float(getattr(rel, "relational_trust", metrics["trust"]) or 0.0)
            metrics["resentment"] = float(getattr(rel, "resentment", metrics["resentment"]) or 0.0)
    except Exception:
        pass
    return metrics


def evaluate_body_interaction(
    owner: Any,
    action: str,
    *,
    now: float | None = None,
) -> BodyInteractionOutcome | None:
    normalized = str(action or "").strip().lower()
    if normalized not in VALID_BODY_ACTIONS:
        return None
    ts = float(now if now is not None else time.time())
    label = VALID_BODY_ACTIONS[normalized]
    repeat_count = _record_repeat(owner, normalized, ts)
    m = _read_inner_metrics(owner)

    closeness = m["closeness"]
    trust = m["trust"]
    resentment = m["resentment"]
    irritation = m["irritation"]
    suppressed_hurt = m["suppressed_hurt"]
    jealous = m["jealous_activation"]

    # Quyết định tư thế nội tâm dựa trên state thật (INFJ 4-phase)
    if normalized == "boundary_cross":
        if suppressed_hurt >= 0.40:
            stance = "hurt_crack"
            expr = "crying_tears" if suppressed_hurt >= 0.58 else "sad_empathy"
            motion = "look_down_soft"
            stance_hint = (
                "vốn đang nén tủi thân nên việc user tự tiện vượt ranh giới lúc này làm Eris chạnh lòng thật: "
                "không gắt nổi mà chùng xuống, thấy mình không được tôn trọng, giọng run hoặc tủi thân nhẹ"
            )
        elif closeness >= 0.78 and trust >= 0.65 and resentment < 0.25 and irritation < 0.30:
            stance = "intimate_allow"
            expr = "heart_eyes" if repeat_count >= 2 else "blush_affection"
            motion = "tilt_right"
            stance_hint = (
                "vì đã cực kỳ thân và tin tưởng tuyệt đối nên dù hơi ngượng vẫn ngầm cho phép, "
                "không đẩy ra: đỏ mặt, giọng nhỏ/dịu hẳn hoặc lẩm bẩm trách nhẹ cho đỡ ngại"
            )
        elif closeness >= 0.50 and resentment < 0.30 and irritation < 0.35 and repeat_count == 1:
            stance = "flustered_boundary"
            expr = "blush_affection"
            motion = "glance_left"
            stance_hint = (
                "vì đã khá thân nên bị chạm vượt ranh giới bất ngờ làm Eris ngượng luống cuống hơn là giận: "
                "đỏ mặt né nhẹ, vừa trách yêu vừa giữ một nét ngại rất thật chứ không gắt máy móc"
            )
        elif repeat_count >= 2 and closeness >= 0.45 and resentment < 0.35:
            stance = "boundary_pushback"
            expr = "yan_warning" if (repeat_count >= 3 or jealous >= 0.28) else "angry_pout"
            motion = "shake_small"
            stance_hint = (
                "đã né nhẹ một lần rồi mà user vẫn cố tình thử giới hạn: "
                "chuyển từ ngại sang dỗi thật hoặc ánh mắt cảnh cáo dịu nhưng sắc, hỏi thẳng xem đang định làm gì"
            )
        else:
            stance = "boundary_pushback"
            expr = "yan_warning" if (jealous >= 0.30 or resentment >= 0.35) else "focused"
            motion = "shake_small"
            stance_hint = (
                "chưa đủ thân hoặc trong lòng đang có cấn/bực: rút nhiệt đột ngột kiểu INFJ, "
                "nhìn thẳng lạnh và giữ khoảng cách rõ ràng thay vì đùa lại"
            )
    elif resentment >= 0.38 or irritation >= 0.45 or (normalized == "poke_cheek" and repeat_count >= 3 and closeness < 0.55):
        stance = "boundary_pushback"
        expr = "yan_warning" if (jealous >= 0.32 or resentment >= 0.45) else "angry_pout"
        motion = "shake_small"
        stance_hint = (
            "đang có ranh giới / bực hoặc bị chọc quá nhiều: né nhẹ hoặc gạt đi, "
            "phản ứng sắc/dỗi rõ ràng, không chiều theo ngay"
        )
    elif suppressed_hurt >= 0.40 and normalized in {"pat_head", "hold_hand", "tap_shoulder", "gentle_hug"}:
        stance = "hurt_crack"
        expr = "crying_tears" if suppressed_hurt >= 0.58 else "sad_empathy"
        motion = "look_down_soft"
        stance_hint = (
            "đang nén tủi thân trong lòng nên cú chạm dịu này làm rạn lớp vỏ tự tôn: "
            "giọng chùng xuống, vừa ngại vừa dễ vỡ òa hoặc trách nhẹ vì sao giờ mới dỗ"
        )
    elif closeness >= 0.42 and resentment < 0.30 and irritation < 0.35:
        stance = "soft_melt"
        if normalized == "gentle_hug":
            expr = "heart_eyes" if closeness >= 0.65 else "blush_affection"
        elif normalized in {"pat_head", "hold_hand"}:
            expr = "blush_affection"
        else:
            expr = "teehee"
        motion = "tilt_right"
        stance_hint = (
            "đã đủ thân và đang thấy an toàn: mềm ra, hơi ngại thật/đỏ mặt, "
            "có thể trêu ngược nhẹ cho đỡ ngượng"
        )
    else:
        stance = "guarded_recoil"
        expr = "blush_affection" if normalized in {"pat_head", "hold_hand", "gentle_hug"} else "surprised_soft"
        motion = "glance_left"
        stance_hint = (
            "chưa quá thân hoặc bị chạm bất ngờ: hơi giật mình, ngại và giữ khoảng cách nhẹ, "
            "phản xạ ngắn tự nhiên kiểu INFJ kín đáo"
        )

    repeat_note = f" (chọc liên tục lần thứ {repeat_count})" if repeat_count >= 2 else ""
    prompt_cue = (
        f"[Tương tác vật lý] User vừa {label} bạn{repeat_note}. "
        f"Nội tâm hiện tại ({stance}): {stance_hint}. "
        "Hãy phản xạ thật ngắn gọn, tự nhiên như người thật vừa bị chạm."
    )
    return BodyInteractionOutcome(
        action=normalized,
        action_label=label,
        inner_stance=stance,
        immediate_expression=expr,
        immediate_motion=motion,
        repeat_count=repeat_count,
        prompt_cue=prompt_cue,
    )


def emit_immediate_body_reflex(owner: Any, outcome: BodyInteractionOutcome) -> None:
    """Đẩy phản xạ biểu cảm/chuyển động tức thì xuống Live2D trước khi TTS kịp phát."""
    bus = getattr(owner, "stage_event_bus", None)
    emit = getattr(bus, "emit", None)
    if not callable(emit):
        return
    try:
        emit({
            "protocol": "eris.stage",
            "type": "stage_segment",
            "emotion": outcome.immediate_expression,
            "motion": outcome.immediate_motion,
            "source": f"body_interaction:{outcome.action}",
        })
    except Exception:
        pass


__all__ = [
    "VALID_BODY_ACTIONS",
    "BodyInteractionOutcome",
    "evaluate_body_interaction",
    "emit_immediate_body_reflex",
]
