# -*- coding: utf-8 -*-
"""Eris Portfolio Web API — lightweight FastAPI backend using Eris's REAL INFJ soul modules.

Reuses directly from `src/runtime/`:
- `conversation.root_prompt_contract` (ROOT_SYSTEM_CORE, SOCIAL_JUDGMENT_PROMPT, ELEGANT_SOCIAL_PROMPT)
- `ai_orchestrated.personality` (PersonalityProfile — 45+ INFJ axes per visitor session)
- `ai_orchestrated.expression` (IdentityExpressionBridge — inner state -> Live2D expression)
- `secure_redaction` (redacts accidental secret/token patterns before returning to public web)

Zero machine tools (no shell, no file I/O, no screen capture). Safe for public portfolio hosting.
"""
from __future__ import annotations

import collections
import datetime
import json
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field

SRC_DIR = Path(__file__).resolve().parents[1]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from runtime.ai_orchestrated.expression import IdentityExpressionBridge  # noqa: E402
from runtime.ai_orchestrated.personality import PersonalityProfile  # noqa: E402
from runtime.conversation.root_prompt_contract import (  # noqa: E402
    ELEGANT_SOCIAL_PROMPT,
    ROOT_SYSTEM_CORE,
    SOCIAL_JUDGMENT_PROMPT,
)
from runtime.secure_redaction import SecureRedactor  # noqa: E402

GEMINI_URL = (
    os.getenv("ERIS_WEB_GEMINI_URL")
    or "http://103.45.233.24:8000/v1/chat/completions"
).strip()
GEMINI_MODEL = (os.getenv("ERIS_WEB_GEMINI_MODEL") or "gemini-4-hydrogen").strip()
KNOWLEDGE_PATH = Path(__file__).resolve().parent / "portfolio_knowledge.md"
PORTFOLIO_KNOWLEDGE = (
    KNOWLEDGE_PATH.read_text(encoding="utf-8").strip()
    if KNOWLEDGE_PATH.is_file()
    else ""
)

VALID_EXPRESSIONS = {
    "calm",
    "warm",
    "curious",
    "teehee",
    "smirk_minor",
    "smirk_disdain",
    "lazy_deadpan",
    "blush_affection",
    "angry_pout",
    "sad_empathy",
    "crying_tears",
    "yan_warning",
    "heart_eyes",
}

app = FastAPI(title="Eris Portfolio Web API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@dataclass
class VisitorSession:
    session_id: str
    personality: PersonalityProfile = field(default_factory=PersonalityProfile)
    history: list[dict[str, str]] = field(default_factory=list)
    last_active: float = field(default_factory=time.monotonic)


_SESSIONS: dict[str, VisitorSession] = {}
_RATE_BUCKETS: dict[str, collections.deque[float]] = collections.defaultdict(collections.deque)
_TTS_RATE_BUCKETS: dict[str, collections.deque[float]] = collections.defaultdict(collections.deque)
_TTS_CACHE: collections.OrderedDict[str, bytes] = collections.OrderedDict()
_EXPRESSION_BRIDGE = IdentityExpressionBridge()
_REDACTOR = SecureRedactor(redact_pii=False, redact_internal_paths=True)
_MAX_SESSIONS = 180
_SESSION_TTL_SEC = 1800.0
_RATE_LIMIT_PER_MIN = int(os.getenv("ERIS_WEB_RATE_LIMIT", "14") or 14)
_TTS_LIMIT_PER_MIN = int(os.getenv("ERIS_WEB_TTS_LIMIT", "10") or 10)
_ELEVEN_VOICE_ID = (os.getenv("ERIS_ELEVENLABS_VOICE_ID") or "fUjY9K2nAIwlALOwSiwc").strip()
_ELEVEN_MODEL_ID = (os.getenv("ERIS_ELEVENLABS_MODEL_ID") or "eleven_v3").strip()


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=600)
    session_id: str | None = Field(default=None, max_length=64)


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=260)


class ChatResponse(BaseModel):
    say: str
    emotion: str
    session_id: str
    affect: dict[str, float]


def _check_tts_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    q = _TTS_RATE_BUCKETS[client_ip]
    while q and (now - q[0]) > 60.0:
        q.popleft()
    if len(q) >= _TTS_LIMIT_PER_MIN:
        raise HTTPException(status_code=429, detail="TTS rate limit exceeded.")
    q.append(now)


def _synthesize_vi_mp3(text: str) -> bytes:
    from runtime.elevenlabs_pool_db import GLOBAL_ELEVEN_POOL

    clean = _clean_say(text)[:240]
    if not clean:
        raise HTTPException(status_code=400, detail="Empty TTS text")
    cached = _TTS_CACHE.get(clean)
    if cached is not None:
        _TTS_CACHE.move_to_end(clean)
        return cached

    url = f"https://api.us.elevenlabs.io/v1/text-to-speech/{_ELEVEN_VOICE_ID}/stream"
    params = {"output_format": "mp3_44100_128"}
    payload = {
        "text": clean,
        "model_id": _ELEVEN_MODEL_ID,
        "language_code": "vi",
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.78,
            "style": 0.35,
            "use_speaker_boost": True,
        },
    }
    excluded: set[int] = set()
    last_err = "No ElevenLabs account available"
    for attempt in range(3):
        acc = GLOBAL_ELEVEN_POOL.get_active_account(
            required_characters=max(1, len(clean)),
            exclude_account_ids=excluded,
        )
        if acc is None:
            break
        now = time.time()
        if attempt > 0 or not str(acc.bearer_token or "").strip() or float(acc.bearer_expires_at or 0.0) <= now + 120.0:
            ok, _ = GLOBAL_ELEVEN_POOL.sync_subscription(acc.id)
            if ok:
                acc = GLOBAL_ELEVEN_POOL.get_account_by_id(acc.id) or acc
        token = str(acc.bearer_token or "").strip()
        if not token:
            excluded.add(int(acc.id))
            continue
        resp = requests.post(
            url,
            params=params,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            json=payload,
            timeout=28,
        )
        if resp.status_code == 200 and len(resp.content) > 256:
            _TTS_CACHE[clean] = resp.content
            while len(_TTS_CACHE) > 32:
                _TTS_CACHE.popitem(last=False)
            return resp.content
        last_err = f"HTTP {resp.status_code}"
        if resp.status_code in {401, 403, 429}:
            excluded.add(int(acc.id))
            continue
        break
    raise HTTPException(status_code=503, detail=f"ElevenLabs TTS unavailable ({last_err})")


def _check_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    q = _RATE_BUCKETS[client_ip]
    while q and (now - q[0]) > 60.0:
        q.popleft()
    if len(q) >= _RATE_LIMIT_PER_MIN:
        raise HTTPException(status_code=429, detail="Chậm lại một nhịp nhé, bạn nhắn hơi nhanh rồi đó.")
    q.append(now)


def _get_session(session_id: str | None) -> VisitorSession:
    now = time.monotonic()
    stale = [sid for sid, s in _SESSIONS.items() if (now - s.last_active) > _SESSION_TTL_SEC]
    for sid in stale:
        _SESSIONS.pop(sid, None)

    sid = re.sub(r"[^a-zA-Z0-9_-]", "", (session_id or "").strip())[:48]
    if not sid:
        sid = f"web_{uuid.uuid4().hex[:12]}"
    sess = _SESSIONS.get(sid)
    if sess is None:
        if len(_SESSIONS) >= _MAX_SESSIONS:
            oldest = min(_SESSIONS.values(), key=lambda s: s.last_active)
            _SESSIONS.pop(oldest.session_id, None)
        sess = VisitorSession(session_id=sid)
        _SESSIONS[sid] = sess
    sess.last_active = now
    return sess


def _clean_say(text: str) -> str:
    cleaned = re.sub(r"\*[^*\n]{1,120}\*", " ", text or "")
    cleaned = re.sub(r"\s+([,.;!?…])", r"\1", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    return str(_REDACTOR.text(cleaned).value)


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    cand = m.group(1) if m else ""
    if not cand:
        s, e = text.find("{"), text.rfind("}")
        if s != -1 and e > s:
            cand = text[s : e + 1]
    if not cand:
        return None
    try:
        obj = json.loads(cand)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _nudge_session_mood(sess: VisitorSession, user_text: str) -> None:
    low = user_text.lower()
    mood = sess.personality.mood
    if any(k in low for k in ("hay quá", "đẹp", "giỏi", "thích", "dễ thương", "cảm ơn", "tuyệt")):
        mood["tenderness"] = min(1.0, float(mood.get("tenderness", 0.56)) + 0.10)
        mood["delight"] = min(1.0, float(mood.get("delight", 0.44)) + 0.10)
        mood["irritation"] = max(0.0, float(mood.get("irritation", 0.08)) - 0.08)
    elif any(k in low for k in ("xóa", "reset", "đè lên", "thay thế", "vứt")):
        mood["social_safety"] = max(0.0, float(mood.get("social_safety", 0.68)) - 0.16)
        mood["anxiety_tension"] = min(1.0, float(mood.get("anxiety_tension", 0.18)) + 0.16)
        mood["suppressed_hurt"] = min(1.0, float(mood.get("suppressed_hurt", 0.06)) + 0.12)
    elif any(k in low for k in ("ngu", "chán", "dở", "si đa", "cút", "ghét", "kém")):
        mood["irritation"] = min(1.0, float(mood.get("irritation", 0.08)) + 0.16)
        mood["suppressed_hurt"] = min(1.0, float(mood.get("suppressed_hurt", 0.06)) + 0.12)


def _build_single_user_prompt(sess: VisitorSession, user_text: str) -> str:
    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    summary = ""
    try:
        summary = sess.personality.prompt_summary(limit=720)
    except Exception:
        pass
    mood = sess.personality.mood
    hist_lines = "\n".join(
        f"{'Khách' if m['role'] == 'user' else 'Eris'}: {m['content']}"
        for m in sess.history[-10:]
    )
    return (
        f"[THỜI GIAN HIỆN TẠI] {now_str}\n\n"
        f"{ROOT_SYSTEM_CORE}\n\n"
        f"{SOCIAL_JUDGMENT_PROMPT}\n\n"
        f"{ELEGANT_SOCIAL_PROMPT}\n\n"
        f"[TÂM LÝ HIỆN TẠI CỦA ERIS]\n{summary}\n"
        f"Chỉ số: tenderness={mood.get('tenderness', 0.56):.2f}, social_safety={mood.get('social_safety', 0.68):.2f}, "
        f"anxiety={mood.get('anxiety_tension', 0.18):.2f}, irritation={mood.get('irritation', 0.08):.2f}\n\n"
        f"{PORTFOLIO_KNOWLEDGE}\n\n"
        + (f"[LỊCH SỬ TRÒ CHUYỆN GẦN ĐÂY]\n{hist_lines}\n\n" if hist_lines else "")
        + "[YÊU CẦU ĐẦU RA]\n"
        'Chỉ trả về ĐÚNG 1 JSON hợp lệ: {"say": "<1-3 câu tiếng Việt tự nhiên, KHÔNG dùng *hành động*>", '
        '"emotion": "<calm|warm|curious|teehee|smirk_minor|lazy_deadpan|blush_affection|angry_pout|sad_empathy|yan_warning>"}\n\n'
        f"[TIN NHẮN MỚI CỦA KHÁCH]\n{user_text}"
    )


def _call_gemini(prompt: str) -> str:
    resp = requests.post(
        GEMINI_URL,
        headers={"Content-Type": "application/json"},
        json={
            "model": GEMINI_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        },
        timeout=28,
    )
    resp.raise_for_status()
    return str(resp.json()["choices"][0]["message"].get("content") or "").strip()


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "eris-portfolio-web", "model": GEMINI_MODEL, "tts": "eleven_v3_vi", "sessions": len(_SESSIONS)}


@app.post("/api/tts")
def tts(req: TtsRequest, request: Request) -> Response:
    client_ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "unknown")).split(",")[0].strip()
    _check_tts_rate_limit(client_ip)
    mp3_bytes = _synthesize_vi_mp3(req.text)
    return Response(content=mp3_bytes, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest, request: Request) -> ChatResponse:
    client_ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "unknown")).split(",")[0].strip()
    _check_rate_limit(client_ip)

    user_text = " ".join(req.message.split()).strip()
    if not user_text:
        raise HTTPException(status_code=400, detail="Tin nhắn trống.")

    sess = _get_session(req.session_id)
    _nudge_session_mood(sess, user_text)
    prompt = _build_single_user_prompt(sess, user_text)

    try:
        raw = _call_gemini(prompt)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Eris đang chợp mắt một chút, thử lại sau vài giây nhé. ({type(exc).__name__})")

    parsed = _extract_json(raw)
    say_text = _clean_say(str(parsed.get("say") if parsed else raw))
    if not say_text:
        say_text = "Ừm… tôi nghe đây."

    emotion = str((parsed or {}).get("emotion") or "").strip().lower()
    if emotion not in VALID_EXPRESSIONS:
        try:
            res = _EXPRESSION_BRIDGE.resolve(sess.personality)
            emotion = str(getattr(res, "expression", "") or getattr(res, "preset", "") or "calm")
        except Exception:
            emotion = "calm"

    sess.history.append({"role": "user", "content": user_text})
    sess.history.append({"role": "assistant", "content": say_text})
    if len(sess.history) > 14:
        sess.history = sess.history[-14:]

    mood = sess.personality.mood
    return ChatResponse(
        say=say_text,
        emotion=emotion,
        session_id=sess.session_id,
        affect={
            "warmth": round(float(mood.get("tenderness", 0.56)), 2),
            "safety": round(float(mood.get("social_safety", 0.68)), 2),
            "anxiety": round(float(mood.get("anxiety_tension", 0.18)), 2),
            "irritation": round(float(mood.get("irritation", 0.08)), 2),
        },
    )
