# -*- coding: utf-8 -*-
"""Ngữ cảnh thời gian chuẩn dùng chung cho toàn bộ runtime Eris.

Khác với ``time.time()`` rải rác để tính timeout/cooldown, ``TemporalContext``
trả lời các câu mà cognition thật sự cần biết:
- hiện tại là ngày nào, thứ mấy, mấy giờ theo múi giờ của người dùng;
- đang là sáng, chiều, tối hay khuya;
- phiên hiện tại đã chạy bao lâu;
- người dùng/ERIS vừa nói cách đây bao lâu;
- lần mở phiên trước là vừa nãy, hôm qua hay nhiều ngày trước.

Mặc định dùng ``Asia/Ho_Chi_Minh``. Có thể đổi bằng biến môi trường
``ERIS_TIMEZONE``. Module chỉ cung cấp evidence; nó không tự ép Eris nhắc giờ
trong mọi câu như một chiếc đồng hồ báo thức mắc chứng thích diễn thuyết.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"

_WEEKDAY_VI = (
    "Thứ Hai",
    "Thứ Ba",
    "Thứ Tư",
    "Thứ Năm",
    "Thứ Sáu",
    "Thứ Bảy",
    "Chủ Nhật",
)


def _safe_epoch(value: Any) -> float:
    try:
        return max(0.0, float(value or 0.0))
    except (TypeError, ValueError):
        return 0.0


def resolve_timezone(name: str | None = None) -> tuple[str, tzinfo]:
    """Trả về tên múi giờ hợp lệ và đối tượng ``ZoneInfo`` tương ứng.

    Nếu config sai, fallback về Việt Nam thay vì làm sập hot path chỉ vì ai đó
    gõ ``Asia/HoChiMinh`` thiếu dấu gạch dưới. Một lỗi cấu hình không đáng được
    quyền kết liễu cả nhân cách VTuber.
    """

    candidate = str(name or os.environ.get("ERIS_TIMEZONE", DEFAULT_TIMEZONE) or DEFAULT_TIMEZONE).strip()
    try:
        return candidate, ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError):
        # Windows không luôn mang sẵn IANA timezone database. Nếu package
        # ``tzdata`` chưa được cài, fallback UTC+7 vẫn giữ đúng giờ Việt Nam
        # thay vì để toàn runtime chết ngay khi import đồng hồ.
        try:
            return DEFAULT_TIMEZONE, ZoneInfo(DEFAULT_TIMEZONE)
        except (ZoneInfoNotFoundError, ValueError):
            return DEFAULT_TIMEZONE, timezone(timedelta(hours=7), name="UTC+07:00")


def classify_time_of_day(hour: int) -> tuple[str, str]:
    """Phân loại giờ địa phương thành nhịp ngày ổn định cho cognition."""

    hour = int(hour) % 24
    if 4 <= hour < 6:
        return "dawn", "rạng sáng"
    if 6 <= hour < 12:
        return "morning", "buổi sáng"
    if 12 <= hour < 14:
        return "noon", "buổi trưa"
    if 14 <= hour < 18:
        return "afternoon", "buổi chiều"
    if 18 <= hour < 22:
        return "evening", "buổi tối"
    return "late_night", "đêm khuya"


def _parse_any_timestamp(value: Any) -> float:
    """Chấp nhận epoch float/int hoặc chuỗi ISO-8601; trả 0.0 nếu không đọc được."""
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    raw = str(value).strip()
    if not raw:
        return 0.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            _, tz = resolve_timezone()
            dt = dt.replace(tzinfo=tz)
        return max(0.0, dt.timestamp())
    except Exception:
        return 0.0


def humanize_duration_vi(seconds: float) -> str:
    """Đổi khoảng thời gian (giây) sang cách nói tự nhiên của con người."""
    secs = max(0.0, float(seconds or 0.0))
    if secs < 180.0:
        return "vài phút"
    if secs < 3600.0:
        return f"cỡ {int(round(secs / 60.0))} phút"
    hours = secs / 3600.0
    if hours < 24.0:
        return f"khoảng {int(round(hours))} tiếng"
    days = secs / 86400.0
    if days < 1.5:
        return "1 ngày"
    if days < 6.0:
        return f"mấy hôm ({int(round(days))} ngày)"
    if days < 11.5:
        return "khoảng 1 tuần"
    if days < 25.0:
        weeks = max(2, int(round(days / 7.0)))
        return f"khoảng {weeks} tuần"
    if days < 46.0:
        return "cỡ 1 tháng"
    if days < 155.0:
        months = max(2, int(round(days / 30.0)))
        return f"cỡ {months} tháng"
    if days < 300.0:
        return "khoảng nửa năm"
    years = max(1, int(round(days / 365.0)))
    return f"khoảng {years} năm"


def humanize_time_distance(
    timestamp: Any,
    *,
    now_epoch: float | None = None,
    fuzzy: bool = True,
) -> str:
    """Chuyển mốc thời gian sang cảm giác thời gian tự nhiên (có độ mờ theo tuổi ký ức)."""
    ts = _parse_any_timestamp(timestamp)
    if ts <= 0.0:
        return ""
    now = _safe_epoch(now_epoch) or time.time()
    delta = now - ts
    if delta < -300.0:
        return ""
    delta = max(0.0, delta)
    if delta < 300.0:
        return "vừa mới nãy"
    if delta < 3600.0:
        return "hồi nãy"
    days = delta / 86400.0
    if days < 1.0:
        return "trong hôm nay"
    if days < 2.0:
        return "hôm qua"
    if days < 6.0:
        return "mấy hôm trước"
    if days < 12.0:
        return "tuần trước"
    if days < 25.0:
        weeks = max(2, int(round(days / 7.0)))
        return f"khoảng {weeks} tuần trước"
    if days < 46.0:
        return "cỡ 1 tháng trước"
    if days < 155.0:
        months = max(2, int(round(days / 30.0)))
        return f"mấy tháng trước (cỡ {months} tháng)"
    if days < 300.0:
        return "hồi nửa năm trước, nhớ hơi mang máng" if fuzzy else "khoảng nửa năm trước"
    years = max(1, int(round(days / 365.0)))
    if fuzzy:
        return f"hồi lâu lắm rồi — nhớ mang máng khoảng {years} năm trước"
    return f"khoảng {years} năm trước"


def _timeline_path() -> "Path":
    from pathlib import Path

    eris_home = os.environ.get("ERIS_HOME", "").strip()
    if eris_home:
        return Path(eris_home) / "memory" / "core" / "relationship_timeline.json"
    return Path.home() / "Documents" / "eris" / ".eris_home" / "memory" / "core" / "relationship_timeline.json"


def load_or_update_relationship_timeline(
    *,
    now_epoch: float | None = None,
    session_gap_threshold_sec: float = 1800.0,
) -> dict[str, Any]:
    """Lưu biên niên sử quan hệ siêu gọn (first_met, last_gap, longest_gap) không tốn LLM."""
    now = _safe_epoch(now_epoch) or time.time()
    path = _timeline_path()
    data: dict[str, Any] = {}
    try:
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
    except Exception:
        data = {}

    first_met = _safe_epoch(data.get("first_met_at")) or now
    last_seen = _safe_epoch(data.get("last_session_at"))
    prev_gap = _safe_epoch(data.get("previous_gap_seconds"))
    longest_gap = _safe_epoch(data.get("longest_gap_seconds"))
    total_sessions = int(data.get("total_sessions") or 0)

    changed = not data
    if last_seen > 0.0:
        gap = max(0.0, now - last_seen)
        if gap >= session_gap_threshold_sec:
            prev_gap = gap
            longest_gap = max(longest_gap, gap)
            total_sessions += 1
            changed = True
    else:
        total_sessions = max(1, total_sessions)
        changed = True

    updated = {
        "first_met_at": first_met,
        "last_session_at": now,
        "previous_gap_seconds": round(prev_gap, 1),
        "longest_gap_seconds": round(longest_gap, 1),
        "total_sessions": total_sessions,
    }
    if changed or (now - last_seen) >= 300.0:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(updated, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return updated


def read_relationship_timeline_summary(*, now_epoch: float | None = None) -> str:
    """Trả 1 câu ngắn gọn (~120 ký tự) về mốc thời gian quan hệ để đưa vào CharacterPortrait."""
    now = _safe_epoch(now_epoch) or time.time()
    path = _timeline_path()
    try:
        if not path.is_file():
            return ""
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return ""
    except Exception:
        return ""

    parts: list[str] = []
    first_met = _safe_epoch(data.get("first_met_at"))
    if first_met > 0.0 and (now - first_met) >= 3600.0:
        parts.append(f"quen nhau từ {humanize_time_distance(first_met, now_epoch=now)}")
    prev_gap = _safe_epoch(data.get("previous_gap_seconds"))
    if prev_gap >= 3600.0:
        parts.append(f"lần xa gần nhất là {humanize_duration_vi(prev_gap)}")
    longest_gap = _safe_epoch(data.get("longest_gap_seconds"))
    if longest_gap >= 86400.0 and longest_gap > prev_gap * 1.15:
        parts.append(f"từng xa lâu nhất {humanize_duration_vi(longest_gap)}")
    if not parts:
        return ""
    return "Biên niên sử quan hệ (cảm giác thời gian tự nhiên): " + "; ".join(parts) + "."


def _calendar_relation(now_local: datetime, previous_epoch: float, timezone: tzinfo) -> tuple[str, str]:
    if previous_epoch <= 0.0:
        return "first_or_unknown_session", "chưa có mốc phiên trước đáng tin"

    previous_local = datetime.fromtimestamp(previous_epoch, timezone)
    seconds = max(0.0, now_local.timestamp() - previous_epoch)
    day_delta = (now_local.date() - previous_local.date()).days

    if seconds <= 180.0:
        return "quick_return", "vừa quay lại sau ít phút"
    if day_delta == 0:
        return "same_day_return", "quay lại trong cùng ngày"
    if day_delta == 1:
        return "yesterday_return", "lần trước là hôm qua"
    if day_delta > 1:
        human = humanize_time_distance(previous_epoch, now_epoch=now_local.timestamp())
        return f"days_ago:{day_delta}", f"lần trước là {human}" if human else f"lần trước cách đây {day_delta} ngày"
    # Đồng hồ hệ thống bị chỉnh lùi hoặc dữ liệu cũ mang timezone khác.
    return "clock_shift_or_future_marker", "mốc phiên trước lệch với đồng hồ hiện tại"


@dataclass(frozen=True, slots=True)
class TemporalContext:
    """Snapshot thời gian bất biến cho đúng một chu kỳ cognition."""

    now_epoch: float
    now_iso: str
    timezone: str
    local_date: str
    local_time: str
    weekday: str
    weekday_vi: str
    hour: int
    minute: int
    time_of_day: str
    time_of_day_vi: str
    is_weekend: bool
    session_started_at: str
    session_elapsed_seconds: float
    since_last_user_turn_seconds: float | None
    since_last_assistant_turn_seconds: float | None
    since_last_session_seconds: float | None
    last_seen_at: str
    calendar_relation: str
    calendar_relation_vi: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_prompt_block(self) -> str:
        """Render block ngắn cho Qwen, kèm luật chống lạm dụng thời gian."""

        payload: dict[str, Any] = {
            "now": self.now_iso,
            "timezone": self.timezone,
            "weekday": self.weekday_vi,
            "time_of_day": self.time_of_day,
            "calendar_relation": self.calendar_relation,
            "session_elapsed_s": round(self.session_elapsed_seconds, 1),
        }
        if self.since_last_user_turn_seconds is not None:
            payload["since_last_user_turn_s"] = round(self.since_last_user_turn_seconds, 1)
        if self.since_last_assistant_turn_seconds is not None:
            payload["since_last_assistant_turn_s"] = round(self.since_last_assistant_turn_seconds, 1)
        if self.since_last_session_seconds is not None:
            payload["since_last_session_s"] = round(self.since_last_session_seconds, 1)

        compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        return "\n".join(
            (
                f"[TEMPORAL_CONTEXT: {compact}]",
                "[TEMPORAL_RULE: dùng mốc này để hiểu 'hôm nay/mai/tối nay/lâu rồi'; "
                "không tự nhắc ngày giờ nếu không liên quan và không đoán hoạt động của người dùng chỉ từ giờ.]",
            )
        )


class TemporalContextBuilder:
    """Dựng ``TemporalContext`` từ đồng hồ và các mốc runtime đã biết."""

    def __init__(self, *, timezone_name: str | None = None, session_started_at: float | None = None) -> None:
        self.timezone_name, self.timezone = resolve_timezone(timezone_name)
        self.session_started_at = _safe_epoch(session_started_at) or time.time()

    def build(
        self,
        *,
        now: float | None = None,
        last_user_turn_at: float | None = None,
        last_assistant_turn_at: float | None = None,
        last_session_at: float | None = None,
        session_started_at: float | None = None,
    ) -> TemporalContext:
        current = _safe_epoch(now) or time.time()
        started = _safe_epoch(session_started_at) or self.session_started_at
        if started > current:
            started = current

        local = datetime.fromtimestamp(current, self.timezone)
        period, period_vi = classify_time_of_day(local.hour)
        previous_session = _safe_epoch(last_session_at)
        relation, relation_vi = _calendar_relation(local, previous_session, self.timezone)

        def age(marker: float | None) -> float | None:
            value = _safe_epoch(marker)
            if value <= 0.0:
                return None
            return max(0.0, current - value)

        previous_local = (
            datetime.fromtimestamp(previous_session, self.timezone).isoformat(timespec="seconds")
            if previous_session > 0.0
            else ""
        )
        started_local = datetime.fromtimestamp(started, self.timezone).isoformat(timespec="seconds")

        return TemporalContext(
            now_epoch=current,
            now_iso=local.isoformat(timespec="seconds"),
            timezone=self.timezone_name,
            local_date=local.date().isoformat(),
            local_time=local.strftime("%H:%M:%S"),
            weekday=local.strftime("%A"),
            weekday_vi=_WEEKDAY_VI[local.weekday()],
            hour=local.hour,
            minute=local.minute,
            time_of_day=period,
            time_of_day_vi=period_vi,
            is_weekend=local.weekday() >= 5,
            session_started_at=started_local,
            session_elapsed_seconds=max(0.0, current - started),
            since_last_user_turn_seconds=age(last_user_turn_at),
            since_last_assistant_turn_seconds=age(last_assistant_turn_at),
            since_last_session_seconds=age(last_session_at),
            last_seen_at=previous_local,
            calendar_relation=relation,
            calendar_relation_vi=relation_vi,
        )


def build_temporal_context_from_runtime(runtime_owner: Any, *, now: float | None = None) -> TemporalContext:
    """Dựng context từ runtime mà không buộc caller biết cấu trúc coordinator."""

    current = _safe_epoch(now) or time.time()
    if runtime_owner is None:
        return TemporalContextBuilder(session_started_at=current).build(now=current)

    started = _safe_epoch(getattr(runtime_owner, "_temporal_session_started_at", 0.0)) or current
    builder = getattr(runtime_owner, "_temporal_context_builder", None)
    configured_timezone, _ = resolve_timezone()
    if not isinstance(builder, TemporalContextBuilder) or builder.timezone_name != configured_timezone:
        # Settings có thể đổi múi giờ khi runtime đang sống. Không giữ builder cũ
        # rồi bắt user restart chỉ vì một string config, nghi lễ đó không cần thiết.
        builder = TemporalContextBuilder(
            timezone_name=configured_timezone,
            session_started_at=started,
        )
        try:
            runtime_owner._temporal_context_builder = builder
        except Exception:
            pass

    last_session_at = 0.0
    try:
        state_getter = getattr(runtime_owner, "_get_internal_state", None)
        state = state_getter() if callable(state_getter) else None
        last_session_at = _safe_epoch(getattr(state, "last_session_ritual_at", 0.0))
    except Exception:
        last_session_at = 0.0

    if not getattr(runtime_owner, "_relationship_timeline_primed", False):
        try:
            load_or_update_relationship_timeline(now_epoch=current)
            runtime_owner._relationship_timeline_primed = True
        except Exception:
            pass

    return builder.build(
        now=current,
        session_started_at=started,
        last_user_turn_at=getattr(runtime_owner, "_temporal_last_user_turn_at", 0.0),
        last_assistant_turn_at=getattr(runtime_owner, "_temporal_last_assistant_turn_at", 0.0),
        last_session_at=last_session_at,
    )


__all__ = [
    "DEFAULT_TIMEZONE",
    "TemporalContext",
    "TemporalContextBuilder",
    "build_temporal_context_from_runtime",
    "classify_time_of_day",
    "humanize_duration_vi",
    "humanize_time_distance",
    "load_or_update_relationship_timeline",
    "read_relationship_timeline_summary",
    "resolve_timezone",
]
