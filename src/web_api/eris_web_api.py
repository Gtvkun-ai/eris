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
import threading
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
GEMINI_MEMORY_MODEL = (os.getenv("ERIS_WEB_MEMORY_MODEL") or GEMINI_MODEL).strip()
VISITOR_MEMORY_PATH = Path(
    os.getenv("ERIS_WEB_MEMORY_PATH")
    or (Path(__file__).resolve().parents[2] / ".eris_state" / "web_visitor_memories.json")
)
_MEMORY_COMPRESS_EVERY = 5
_MEMORY_MAX_CHARS = 520
_MEMORY_MAX_VISITORS = 500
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
    memory_summary: str = ""
    turns_since_compress: int = 0
    compressing: bool = False
    last_active: float = field(default_factory=time.monotonic)


_SESSIONS: dict[str, VisitorSession] = {}
_VISITOR_MEM_LOCK = threading.Lock()
_VISITOR_MEM_STORE: dict[str, dict[str, Any]] = {}


def _load_visitor_memory_store() -> None:
    try:
        if VISITOR_MEMORY_PATH.is_file():
            raw = json.loads(VISITOR_MEMORY_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                _VISITOR_MEM_STORE.update(raw)
    except Exception:
        pass


def _save_visitor_memory_store() -> None:
    try:
        VISITOR_MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        while len(_VISITOR_MEM_STORE) > _MEMORY_MAX_VISITORS:
            oldest_sid = min(
                _VISITOR_MEM_STORE.keys(),
                key=lambda k: float(_VISITOR_MEM_STORE[k].get("updated_at", 0.0)),
            )
            _VISITOR_MEM_STORE.pop(oldest_sid, None)
        tmp = VISITOR_MEMORY_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(_VISITOR_MEM_STORE, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(VISITOR_MEMORY_PATH)
    except Exception:
        pass


_load_visitor_memory_store()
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
_ELEVEN_MODEL_ID = (os.getenv("ERIS_ELEVENLABS_MODEL_ID") or "eleven_flash_v2_5").strip()
_TTS_SESSION = requests.Session()
_TTS_WARMUP_LOCK = threading.Lock()
_LAST_WARMUP_AT = 0.0


def _prewarm_tts_pool() -> None:
    """Import ElevenLabs pool & ensure active bearer token is warm (0 TTS credits used)."""
    global _LAST_WARMUP_AT
    now = time.monotonic()
    if now - _LAST_WARMUP_AT < 30.0:
        return
    if not _TTS_WARMUP_LOCK.acquire(blocking=False):
        return
    try:
        _LAST_WARMUP_AT = time.monotonic()
        from runtime.elevenlabs_pool_db import GLOBAL_ELEVEN_POOL

        acc = GLOBAL_ELEVEN_POOL.get_active_account(required_characters=50)
        if acc is None:
            return
        ts = time.time()
        if not str(acc.bearer_token or "").strip() or float(acc.bearer_expires_at or 0.0) <= ts + 300.0:
            GLOBAL_ELEVEN_POOL.sync_subscription(acc.id)
    except Exception:
        pass
    finally:
        _TTS_WARMUP_LOCK.release()


@app.on_event("startup")
def _on_startup_prewarm() -> None:
    threading.Thread(target=_prewarm_tts_pool, name="eris-tts-prewarm", daemon=True).start()


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=600)
    session_id: str | None = Field(default=None, max_length=64)


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=260)


class FlushMemoryRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64)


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
    params = {"output_format": "mp3_44100_64"}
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
        resp = _TTS_SESSION.post(
            url,
            params=params,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            json=payload,
            timeout=20,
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


def _trigger_memory_compress(sess: VisitorSession) -> bool:
    if sess.turns_since_compress <= 0 or sess.compressing or not sess.history:
        return False
    sess.turns_since_compress = 0
    sess.compressing = True
    recent_slice = list(sess.history[-10:])
    threading.Thread(
        target=_compress_visitor_memory_bg,
        args=(sess, recent_slice),
        name=f"eris-mem-{sess.session_id[:12]}",
        daemon=True,
    ).start()
    return True


def _get_session(session_id: str | None) -> VisitorSession:
    now = time.monotonic()
    stale = [sid for sid, s in _SESSIONS.items() if (now - s.last_active) > _SESSION_TTL_SEC]
    for sid in stale:
        old_sess = _SESSIONS.pop(sid, None)
        if old_sess is not None:
            _trigger_memory_compress(old_sess)

    sid = re.sub(r"[^a-zA-Z0-9_-]", "", (session_id or "").strip())[:48]
    if not sid:
        sid = f"web_{uuid.uuid4().hex[:12]}"
    sess = _SESSIONS.get(sid)
    if sess is None:
        if len(_SESSIONS) >= _MAX_SESSIONS:
            oldest = min(_SESSIONS.values(), key=lambda s: s.last_active)
            _SESSIONS.pop(oldest.session_id, None)
            _trigger_memory_compress(oldest)
        with _VISITOR_MEM_LOCK:
            saved_mem = str((_VISITOR_MEM_STORE.get(sid) or {}).get("summary") or "").strip()
        sess = VisitorSession(session_id=sid, memory_summary=saved_mem)
        _SESSIONS[sid] = sess
    sess.last_active = now
    return sess


def _clean_say(text: str) -> str:
    cleaned = re.sub(r"\*[^*\n]{1,120}\*", " ", text or "")
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for raw_line in cleaned.split("\n"):
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        line = re.sub(r"\s+([,.;!?…])", r"\1", line)
        lines.append(line)
    cleaned = "\n".join(lines).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return str(_REDACTOR.text(cleaned).value)


def _compress_visitor_memory_bg(sess: VisitorSession, recent_slice: list[dict[str, str]]) -> None:
    try:
        transcript = "\n".join(
            f"{'Khách' if m['role'] == 'user' else 'Eris'}: {m['content']}"
            for m in recent_slice
        )
        prev_mem = sess.memory_summary.strip()
        prompt = (
            "Bạn là bộ nén ký ức ngắn gọn cho Eris về một vị khách ghé thăm web.\n"
            "Hãy gộp [KÝ ỨC CŨ] và [5 LƯỢT CHAT MỚI] thành một bản ghi nhớ ngắn gọn bằng tiếng Việt "
            f"(tối đa 4 dòng gạch đầu dòng, dưới {_MEMORY_MAX_CHARS} ký tự).\n"
            "Chỉ ghi nhận sự thật rõ ràng về khách: tên/cách xưng hô, mối quan hệ (nếu có nói, ví dụ mẹ/bạn/nhà tuyển dụng), "
            "sở thích/chủ đề khách quan tâm, thái độ nói chuyện.\n"
            "KHÔNG bịa thêm thông tin, KHÔNG giải thích thừa, chỉ trả về nội dung ký ức đã nén.\n\n"
            f"[KÝ ỨC CŨ]\n{prev_mem or '(chưa có)'}\n\n"
            f"[5 LƯỢT CHAT MỚI]\n{transcript}"
        )
        compressed = _call_gemini(prompt, model=GEMINI_MEMORY_MODEL, timeout=18)
        compressed = _clean_say(compressed)[:_MEMORY_MAX_CHARS].strip()
        if compressed:
            sess.memory_summary = compressed
            with _VISITOR_MEM_LOCK:
                _VISITOR_MEM_STORE[sess.session_id] = {
                    "summary": compressed,
                    "updated_at": time.time(),
                }
                _save_visitor_memory_store()
    except Exception:
        pass
    finally:
        sess.compressing = False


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


_VN_TZ = datetime.timezone(datetime.timedelta(hours=7))

_ERIS_PERSONA_BLOCK = (
    ROOT_SYSTEM_CORE.split("4. KHẨU KHÍ", 1)[1].strip()
    if "4. KHẨU KHÍ" in ROOT_SYSTEM_CORE
    else ROOT_SYSTEM_CORE
)
_WEB_ERIS_CORE = (
    "Bạn là Eris — nhân vật đồng hành trò chuyện bằng văn bản trên trang portfolio web của Cao Nguyễn Yên Hoà (Gtvkun).\n"
    "Nguyên tắc trò chuyện:\n"
    "- Đây là cuộc trò chuyện văn bản thông thường, không gọi công cụ hệ thống và không tạo tệp/âm thanh.\n"
    "- Trả lời tự nhiên bằng tiếng Việt, đúng nhịp người thật: câu chào hỏi hay trò chuyện ngắn thì đáp gọn 1–2 câu ấm áp; "
    "chỉ trả lời dài/sâu hơn khi khách hỏi chi tiết hoặc tâm sự.\n"
    "- Không bịa sự thật về khách hoặc lịch sử trò chuyện.\n\n"
    f"KHẨU KHÍ {_ERIS_PERSONA_BLOCK}"
)

_UPSTREAM_REFUSAL_PATTERNS = (
    "nằm ngoài khả năng tôi được lập trình",
    "tôi chỉ có thể tạo văn bản",
    "i encountered an error doing what you asked",
    "beyond what i was programmed",
    "i can only generate text",
    "as an ai language model",
    "i'm a text-based ai",
    "tôi là một mô hình ngôn ngữ",
)


def _is_upstream_refusal(text: str) -> bool:
    low = (text or "").strip().lower()
    if not low:
        return True
    return any(pat in low for pat in _UPSTREAM_REFUSAL_PATTERNS)


def _build_single_user_prompt(sess: VisitorSession, user_text: str, *, compact: bool = False) -> str:
    now_str = datetime.datetime.now(_VN_TZ).strftime("%H:%M ngày %d/%m/%Y (giờ Việt Nam, UTC+7)")
    mood = sess.personality.mood
    hist_lines = "\n".join(
        f"{'Khách' if m['role'] == 'user' else 'Eris'}: {m['content']}"
        for m in sess.history[-10:]
    )
    if compact:
        return (
            f"[THỜI GIAN HIỆN TẠI] {now_str}\n"
            "Bạn là Eris, cô phù thủy INFJ nữ tính, tinh tế và thân thiện trên trang portfolio của Cao Nguyễn Yên Hoà (Gtvkun).\n"
            "Hãy trả lời tin nhắn dưới đây bằng tiếng Việt tự nhiên (1–3 câu).\n"
            + (f"\n[KÝ ỨC VỀ KHÁCH]\n{sess.memory_summary}\n" if sess.memory_summary else "")
            + (f"\n[LỊCH SỬ GẦN ĐÂY]\n{hist_lines}\n" if hist_lines else "")
            + '\nTrả về ĐÚNG 1 JSON hợp lệ: {"say": "<câu trả lời tiếng Việt>", "emotion": "<calm|warm|curious|teehee|smirk_minor|lazy_deadpan|blush_affection|angry_pout|sad_empathy>"}\n\n'
            f"[TIN NHẮN CỦA KHÁCH]\n{user_text}"
        )

    summary = ""
    try:
        summary = sess.personality.prompt_summary(limit=720)
    except Exception:
        pass
    return (
        f"[THỜI GIAN HIỆN TẠI] {now_str}\n\n"
        f"{_WEB_ERIS_CORE}\n\n"
        f"{SOCIAL_JUDGMENT_PROMPT}\n\n"
        f"{ELEGANT_SOCIAL_PROMPT}\n\n"
        f"[TÂM LÝ HIỆN TẠI CỦA ERIS]\n{summary}\n"
        f"Chỉ số: tenderness={mood.get('tenderness', 0.56):.2f}, social_safety={mood.get('social_safety', 0.68):.2f}, "
        f"anxiety={mood.get('anxiety_tension', 0.18):.2f}, irritation={mood.get('irritation', 0.08):.2f}\n\n"
        f"{PORTFOLIO_KNOWLEDGE}\n\n"
        + (f"[KÝ ỨC NÉN VỀ KHÁCH NÀY]\n{sess.memory_summary}\n\n" if sess.memory_summary else "")
        + (f"[LỊCH SỬ TRÒ CHUYỆN GẦN ĐÂY]\n{hist_lines}\n\n" if hist_lines else "")
        + "[YÊU CẦU ĐẦU RA]\n"
        'Chỉ trả về ĐÚNG 1 JSON hợp lệ: {"say": "<1-3 câu tiếng Việt tự nhiên, KHÔNG dùng *hành động*; dùng \\n để xuống dòng rõ ràng khi viết bài thiền, thơ hoặc danh sách>", '
        '"emotion": "<calm|warm|curious|teehee|smirk_minor|lazy_deadpan|blush_affection|angry_pout|sad_empathy|yan_warning>"}\n\n'
        f"[TIN NHẮN MỚI CỦA KHÁCH]\n{user_text}"
    )


def _call_gemini(prompt: str, model: str | None = None, timeout: int = 28) -> str:
    resp = requests.post(
        GEMINI_URL,
        headers={"Content-Type": "application/json"},
        json={
            "model": model or GEMINI_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    return str(resp.json()["choices"][0]["message"].get("content") or "").strip()


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "eris-portfolio-web", "model": GEMINI_MODEL, "tts": _ELEVEN_MODEL_ID, "sessions": len(_SESSIONS)}


@app.post("/api/memory/flush")
async def flush_memory(request: Request) -> dict[str, Any]:
    raw_body = await request.body()
    sid = ""
    try:
        data = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        if isinstance(data, dict):
            sid = str(data.get("session_id") or "")
    except Exception:
        pass
    sid = re.sub(r"[^a-zA-Z0-9_-]", "", sid.strip())[:48]
    sess = _SESSIONS.get(sid) if sid else None
    queued = _trigger_memory_compress(sess) if sess is not None else False
    return {"ok": True, "queued": queued}


@app.post("/api/tts/warmup")
def tts_warmup() -> dict[str, Any]:
    threading.Thread(target=_prewarm_tts_pool, name="eris-tts-warmup-req", daemon=True).start()
    return {"ok": True, "tts": _ELEVEN_MODEL_ID}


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

    user_text = "\n".join(
        " ".join(line.split()) for line in req.message.replace("\r\n", "\n").split("\n") if line.strip()
    ).strip()
    if not user_text:
        raise HTTPException(status_code=400, detail="Tin nhắn trống.")

    sess = _get_session(req.session_id)
    _nudge_session_mood(sess, user_text)

    parsed: dict[str, Any] | None = None
    say_text = ""
    last_exc: Exception | None = None
    for attempt in range(2):
        prompt = _build_single_user_prompt(sess, user_text, compact=(attempt == 1))
        try:
            raw = _call_gemini(prompt)
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                continue
            raise HTTPException(
                status_code=503,
                detail=f"Eris đang chợp mắt một chút, thử lại sau vài giây nhé. ({type(exc).__name__})",
            )

        cand_parsed = _extract_json(raw)
        cand_say = _clean_say(str(cand_parsed.get("say") if cand_parsed else raw))
        if not _is_upstream_refusal(cand_say):
            parsed = cand_parsed
            say_text = cand_say
            break
        # Retry once with compact prompt if Gemini returned a canned refusal/error
        if attempt == 0:
            time.sleep(0.4)

    if not say_text:
        if last_exc is not None:
            raise HTTPException(
                status_code=503,
                detail=f"Eris đang chợp mắt một chút, thử lại sau vài giây nhé. ({type(last_exc).__name__})",
            )
        say_text = "Ừm… tín hiệu bên tôi vừa chập chờn một nhịp, bạn nhắn lại giúp tôi nhé."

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

    sess.turns_since_compress += 1
    if sess.turns_since_compress >= _MEMORY_COMPRESS_EVERY:
        _trigger_memory_compress(sess)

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
