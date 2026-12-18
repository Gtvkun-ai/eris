# -*- coding: utf-8 -*-
"""Lean ElevenLabs v3 TTS synthesizer & non-blocking Windows speaker player.

Uses `runtime.elevenlabs_pool_db` directly (zero legacy bloat) and streams audio_start /
audio_playback_done events to both Godot (4242) and Live2D (4252).
"""
from __future__ import annotations

import concurrent.futures
import io
import json
import os
import re
import socket
import threading
import time
import wave
from typing import Any

import requests

from eris_secrets import get_config, get_secret


def default_voice_id() -> str:
    return (
        os.getenv("ERIS_ELEVENLABS_VOICE_ID")
        or str(get_config("tts.elevenlabs_voice_id", default="") or "")
        or "fUjY9K2nAIwlALOwSiwc"
    ).strip()


def default_model_id() -> str:
    return (
        os.getenv("ERIS_ELEVENLABS_MODEL_ID")
        or str(get_config("tts.elevenlabs_model_id", default="") or "")
        or "eleven_v3"
    ).strip()


def _pcm24k_to_wav(pcm_bytes: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _acquire_elevenlabs_auth(
    required_chars: int,
    *,
    exclude_ids: set[int] | None = None,
    force_refresh: bool = False,
) -> tuple[str, str, int | None]:
    # 1. Use GLOBAL_ELEVEN_POOL with automatic Firebase token refresh
    try:
        from runtime.elevenlabs_pool_db import GLOBAL_ELEVEN_POOL

        acc = GLOBAL_ELEVEN_POOL.get_active_account(
            required_characters=max(1, required_chars),
            exclude_account_ids=exclude_ids,
        )
        if acc is not None:
            now = time.time()
            needs_refresh = (
                force_refresh
                or not str(acc.bearer_token or "").strip()
                or float(acc.bearer_expires_at or 0.0) <= now + 120.0
            )
            if needs_refresh:
                ok, _msg = GLOBAL_ELEVEN_POOL.sync_subscription(acc.id)
                if ok:
                    acc = GLOBAL_ELEVEN_POOL.get_account_by_id(acc.id) or acc
            if acc and str(acc.bearer_token or "").strip():
                return "bearer", str(acc.bearer_token).strip(), int(acc.id)
    except Exception as exc:
        print(f"[Eris][TTS][WARN] Pool lookup error: {exc}", flush=True)

    # 2. Fallback to direct secrets/env
    bearer = os.getenv("ELEVENLABS_BEARER_TOKEN") or str(get_secret("ELEVENLABS_BEARER_TOKEN", default="") or "")
    if bearer.strip():
        return "bearer", bearer.strip(), None
    api_key = os.getenv("ELEVENLABS_API_KEY") or str(get_secret("ELEVENLABS_API_KEY", default="") or "")
    if api_key.strip():
        return "api_key", api_key.strip(), None
    raise RuntimeError("Missing ElevenLabs token/pool account")


def synthesize_elevenlabs_wav(
    text: str,
    *,
    voice: str = "",
    model: str = "",
    language_hint: str = "vi",
) -> bytes:
    clean = re.sub(r"```.*?```", " ", text or "", flags=re.S).strip()
    if not clean:
        raise ValueError("Empty TTS text")

    v_id = (voice or default_voice_id()).strip()
    m_id = (model or default_model_id()).strip()
    url = f"https://api.us.elevenlabs.io/v1/text-to-speech/{v_id}/stream"
    params = {"output_format": "pcm_24000"}
    payload: dict[str, Any] = {
        "text": clean,
        "model_id": m_id,
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.78,
            "style": 0.35,
            "use_speaker_boost": True,
        },
    }
    if language_hint in {"vi", "ja", "en"}:
        payload["language_code"] = language_hint

    excluded: set[int] = set()
    last_err: Exception | None = None
    for attempt in range(3):
        auth_type, token, account_id = _acquire_elevenlabs_auth(
            len(clean),
            exclude_ids=excluded,
            force_refresh=(attempt > 0),
        )
        headers = {
            "Accept": "application/octet-stream",
            "Content-Type": "application/json",
            "Origin": "https://elevenlabs.io",
            "Referer": "https://elevenlabs.io/",
            "User-Agent": "Mozilla/5.0",
        }
        if auth_type == "bearer":
            headers["authorization"] = f"Bearer {token}"
        else:
            headers["xi-api-key"] = token

        resp = requests.post(url, params=params, headers=headers, json=payload, timeout=30)
        if resp.status_code == 200:
            return _pcm24k_to_wav(resp.content)

        last_err = requests.HTTPError(f"{resp.status_code} {resp.reason}: {resp.text[:160]}", response=resp)
        if account_id is not None and resp.status_code in {401, 403, 429}:
            try:
                from runtime.elevenlabs_pool_db import GLOBAL_ELEVEN_POOL

                if resp.status_code == 429:
                    GLOBAL_ELEVEN_POOL.mark_cooling(account_id, seconds=300.0)
                excluded.add(account_id)
            except Exception:
                pass
            continue
        resp.raise_for_status()

    if last_err is not None:
        raise last_err
    raise RuntimeError("ElevenLabs synthesis failed")


def _build_wav_lip_sync(pcm_bytes: bytes, sample_rate: int, frame_ms: int = 25) -> tuple[list[float], list[float], int]:
    """Extract per-frame RMS openness (`audio_envelope`) and vowel brightness (`audio_mouth_shape`: o/u -> a -> i/e)."""
    import numpy as np

    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    total = len(samples)
    if total == 0 or sample_rate <= 0:
        return [], [], 0
    dur_ms = int(round((total / float(sample_rate)) * 1000.0))
    step = max(1, int(round(sample_rate * (frame_ms / 1000.0))))
    n_frames = min(2400, max(1, int((total + step - 1) // step)))

    raw_rms = np.zeros(n_frames, dtype=np.float32)
    raw_zcr = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        seg = samples[i * step : min(total, (i + 1) * step)]
        if len(seg) == 0:
            continue
        raw_rms[i] = float(np.sqrt(np.mean(seg * seg)))
        if len(seg) > 1:
            zc = float(np.mean((seg[:-1] * seg[1:]) < 0.0))
            raw_zcr[i] = zc

    peak = float(np.percentile(raw_rms, 95)) if n_frames > 4 else float(np.max(raw_rms))
    scale = max(peak, 0.06)
    envelope: list[float] = []
    shapes: list[float] = []
    cur_env = 0.0
    for i in range(n_frames):
        norm = max(0.0, (float(raw_rms[i]) - 0.008) / scale)
        target = min(0.90, (norm ** 0.78) * 0.88)
        alpha = 0.68 if target > cur_env else 0.40
        cur_env = cur_env + (target - cur_env) * alpha
        envelope.append(round(cur_env, 3))
        # Map zero-crossing rate -> vowel width [0.0=rounded o/u .. 0.5=a .. 1.0=wide i/e]
        shape = max(0.0, min(1.0, (float(raw_zcr[i]) - 0.03) / 0.22))
        shapes.append(round(shape, 3))
    return envelope, shapes, dur_ms


def _split_tts_sentences(text: str, *, max_single_chars: int = 220) -> list[str]:
    """Keep normal replies as ONE smooth ElevenLabs call; strip code & *roleplay* markers."""
    clean = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    clean = re.sub(r"\*[^*\n]{1,120}\*", " ", clean)
    clean = " ".join(clean.split()).strip()
    if not clean:
        return []
    if len(clean) <= max_single_chars:
        return [clean]
    parts = re.split(r"(?<=[。！？])|(?<=[.!?…])\s+", clean)
    merged: list[str] = []
    for p in parts:
        seg = p.strip()
        if not seg:
            continue
        if merged and len(merged[-1]) + len(seg) <= max_single_chars:
            merged[-1] = f"{merged[-1]} {seg}" if merged[-1][-1] not in "。！？" else f"{merged[-1]}{seg}"
        else:
            merged.append(seg)
    return merged or [clean]


class VoicePlayer:
    """Async multi-segment streaming TTS with prefetch, cancellation, and WAV lip-sync."""

    def __init__(
        self,
        *,
        godot_host: str = "127.0.0.1",
        godot_port: int = 4242,
        live2d_host: str = "127.0.0.1",
        live2d_port: int = 4252,
    ) -> None:
        self.godot_addr = (godot_host, godot_port)
        self.live2d_addr = (live2d_host, live2d_port)
        self._lock = threading.Lock()
        self._gen_lock = threading.Lock()
        self._play_gen = 0
        self._output = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="eris-audio")
        self._synth = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="eris-tts")
        self._seq = 0
        self.last_audio_done_at = 0.0

    def is_speaking(self) -> bool:
        return self._lock.locked()

    def cancel_current(self) -> None:
        with self._gen_lock:
            self._play_gen += 1

    def _send_udp(self, addr: tuple[str, int], payload: dict[str, Any]) -> None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.sendto(json.dumps(payload, ensure_ascii=False).encode("utf-8"), addr)
        except OSError:
            pass

    def speak_async(
        self,
        text: str,
        *,
        turn_id: str,
        emotion: str = "calm",
        language: str = "ja",
        on_audio_ready: Any = None,
        interrupt: bool = True,
    ) -> None:
        segments = _split_tts_sentences(text)
        if not segments:
            if callable(on_audio_ready):
                on_audio_ready(0.0)
            return
        with self._gen_lock:
            if interrupt:
                self._play_gen += 1
            # A queued continuation can synthesize while the previous turn plays.
            # Interrupts wait for the owner to discard superseded turns first.
            first = None if interrupt else self._synth.submit(
                synthesize_elevenlabs_wav, segments[0], language_hint=language,
            )
            self._output.submit(
                self._speak_worker, segments, turn_id, emotion, language, on_audio_ready, self._play_gen, first,
            )

    def _speak_worker(
        self,
        segments: list[str],
        turn_id: str,
        emotion: str,
        language: str,
        on_audio_ready: Any = None,
        gen: int = 0,
        first: concurrent.futures.Future[bytes] | None = None,
    ) -> None:
        if self._play_gen != gen:
            if first is not None:
                first.cancel()
            return
        next_future = first or self._synth.submit(synthesize_elevenlabs_wav, segments[0], language_hint=language)
        try:
            with self._lock:
                if self._play_gen != gen:
                    return
                total_segs = len(segments)
                bubble_released = False
                try:
                    for seg_idx, seg_text in enumerate(segments):
                        if self._play_gen != gen:
                            break
                        t0 = time.monotonic()
                        try:
                            while not next_future.done() and time.monotonic() - t0 < 35:
                                if self._play_gen != gen:
                                    return
                                concurrent.futures.wait([next_future], timeout=0.04)
                            wav_bytes = next_future.result(timeout=0)
                        except Exception as exc:
                            print(f"[Eris][TTS] Segment {seg_idx + 1}/{total_segs} failed: {exc}", flush=True)
                            if not bubble_released and callable(on_audio_ready) and self._play_gen == gen:
                                bubble_released = True
                                on_audio_ready(0.0)
                            break

                        if self._play_gen != gen:
                            break

                        # Kick off prefetch of segment (seg_idx + 1) BEFORE playing current segment!
                        if seg_idx + 1 < total_segs and self._play_gen == gen:
                            next_future = self._synth.submit(
                                synthesize_elevenlabs_wav,
                                segments[seg_idx + 1],
                                language_hint=language,
                            )

                        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                            sr = wf.getframerate()
                            frames = wf.readframes(wf.getnframes())

                        envelope, mouth_shape, dur_ms = _build_wav_lip_sync(frames, sr, frame_ms=25)
                        print(
                            f"[Eris][TTS] Seg {seg_idx + 1}/{total_segs} OK ({language}, {dur_ms}ms, took {time.monotonic() - t0:.2f}s)",
                            flush=True,
                        )

                        if self._play_gen != gen:
                            break
                        if not bubble_released and callable(on_audio_ready):
                            bubble_released = True
                            try:
                                on_audio_ready(float(dur_ms))
                            except Exception:
                                pass

                        self._seq += 1
                        ev_id = f"voice_{self._seq}_{int(time.time() * 1000)}"
                        self._send_udp(
                            self.godot_addr,
                            {
                                "type": "tts_event",
                                "event_type": "audio_start",
                                "turn_id": turn_id,
                                "segment_id": seg_idx,
                                "segment_count": total_segs,
                                "audio_duration_ms": float(dur_ms),
                            },
                        )
                        self._send_udp(
                            self.live2d_addr,
                            {
                                "protocol": "eris.stage",
                                "type": "audio_playback_started",
                                "event_id": ev_id,
                                "turn_id": turn_id,
                                "seq": self._seq,
                                "segment_id": seg_idx,
                                "emotion": emotion,
                                "tts_text": seg_text[:240],
                                "data": {
                                    "audio_envelope": envelope,
                                    "audio_mouth_shape": mouth_shape,
                                    "audio_frame_ms": 25,
                                    "audio_duration_ms": dur_ms,
                                },
                            },
                        )
                        try:
                            import numpy as np
                            import sounddevice as sd

                            pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
                            # Soft 10ms fade-in / 20ms fade-out + 30ms lead / 280ms tail silence
                            # so Windows PortAudio/WASAPI drains its hardware buffer cleanly without clipping the tail!
                            fi = min(int(sr * 0.010), len(pcm) // 4)
                            fo = min(int(sr * 0.020), len(pcm) // 4)
                            if fi > 0:
                                pcm[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
                            if fo > 0:
                                pcm[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)
                            lead_pad = np.zeros(int(sr * 0.030), dtype=np.float32)
                            tail_pad = np.zeros(int(sr * 0.280), dtype=np.float32)
                            padded = np.concatenate([lead_pad, pcm, tail_pad])
                            # Only this worker touches PortAudio, even on barge-in.
                            block = max(1, sr // 50)
                            stream = sd.OutputStream(samplerate=sr, channels=1, dtype="float32", blocksize=block)
                            try:
                                stream.start()
                                for offset in range(0, len(padded), block):
                                    if self._play_gen != gen:
                                        stream.abort()
                                        break
                                    stream.write(padded[offset:offset + block, None])
                                else:
                                    stream.stop()
                            finally:
                                stream.close()
                        except Exception as sd_exc:
                            if self._play_gen != gen:
                                break
                            print(f"[Eris][TTS][WARN] sounddevice failed ({sd_exc}), falling back to winsound", flush=True)
                            try:
                                import winsound

                                winsound.PlaySound(wav_bytes, winsound.SND_MEMORY)
                            except Exception as ws_exc:
                                print(f"[Eris][TTS][ERR] winsound failed: {ws_exc}", flush=True)
                                time.sleep(max(0.2, dur_ms / 1000.0))
                finally:
                    self.last_audio_done_at = time.monotonic()
                    superseded = bool(self._play_gen != gen)
                    if not bubble_released and not superseded and callable(on_audio_ready):
                        try:
                            on_audio_ready(0.0)
                        except Exception:
                            pass
                    self._seq += 1
                    done_ev_id = f"voice_done_{self._seq}_{int(time.time() * 1000)}"
                    self._send_udp(
                        self.godot_addr,
                        {
                            "type": "tts_event",
                            "event_type": "audio_playback_done",
                            "turn_id": turn_id,
                            "segment_id": max(0, total_segs - 1),
                            "segment_count": total_segs,
                        },
                    )
                    for addr in (self.live2d_addr, self.godot_addr):
                        self._send_udp(
                            addr,
                            {
                                "protocol": "eris.stage",
                                "type": "audio_playback_done",
                                "event_id": done_ev_id,
                                "turn_id": turn_id,
                                "seq": self._seq,
                                "emotion": emotion,
                            },
                        )
        finally:
            next_future.cancel()
