"""Small, local evidence ledger. Only learner utterances or graded work count."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

LEVELS = {
    "seen": "Đã gặp",
    "confused": "Cần giải thích lại",
    "explained": "Tự giải thích được",
    "applied": "Đã vận dụng",
    "verified": "Đã kiểm chứng",
}


def clean(text: Any) -> str:
    return " ".join(text.split()) if isinstance(text, str) else ""


def evidence_from_turn(observation: dict, user_text: str) -> dict:
    """Bind a model assessment to an exact excerpt of this turn before crossing MCP."""
    quote = clean(observation.get("evidence"))
    concept = clean(observation.get("concept"))[:100]
    kind = observation.get("kind")
    if not concept or not quote or quote not in clean(user_text) or len(quote) > 320:
        return {}
    if kind not in ("confused", "explained", "applied"):
        return {}
    if kind != "confused":
        # Acknowledgments, questions and bare repetitions cannot establish comprehension.
        words = set(quote.casefold().split()) - set(concept.casefold().split())
        words -= {"đã", "rồi", "hiểu", "ừ", "ok", "thầy", "tôi", "sư", "phụ", "vâng", "em", "dạ"}
        if len(words) < 5 or "?" in quote or not clean(observation.get("reason")):
            return {}
    return {"concept": concept, "kind": kind, "evidence": quote, "reason": clean(observation.get("reason"))[:150]}


def record(ledger: dict, concept: str, kind: str, evidence: str, page: int, reason: str = "") -> bool:
    concept = clean(concept)[:100]
    if not concept or kind not in LEVELS:
        return False
    key = concept.casefold()
    previous = ledger.get(key, {})
    events = previous.get("events", [])
    quote = clean(evidence)[:320]
    if kind == "seen" and previous:
        return False
    if kind != "seen" and not quote:
        return False
    prior = previous.get("level")
    if kind != "confused" or prior == "confused":
        if any(event["evidence"].casefold() == quote.casefold() for event in events):
            return False
    level = kind
    if kind == "explained" and prior in ("applied", "verified"):
        level = prior
    if kind == "applied" and prior in ("explained", "applied", "verified"):
        level = "verified"
    event = dict(kind=kind, evidence=quote, reason=clean(reason)[:150], page=page, ts=time.time())
    ledger[key] = dict(previous, concept=concept, level=level, page=page, events=[*events[-5:], event])
    return True


def profile_path(storage: Path | None, pdf: str) -> Path | None:
    if not storage or not pdf:
        return None
    target = Path(pdf)
    try:
        stat = target.stat()
    except OSError:
        return None
    identity = f"{os.path.normcase(str(target.resolve()))}|{stat.st_size}|{stat.st_mtime_ns}"
    name = hashlib.sha256(identity.encode()).hexdigest()[:24]
    return storage / "learners" / f"{name}.json"


def restore(path: Path | None) -> dict:
    if not path or not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(obj, dict) and isinstance(obj.get("learner"), dict):
            return obj
    except (OSError, ValueError):
        pass
    return {}


def persist(path: Path | None, state: dict) -> None:
    if not path:
        return
    data = {key: state[key] for key in ("learner", "learning_contract", "lesson_focus")}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)
