# -*- coding: utf-8 -*-
"""tools/render_studio_video.py
Pipeline tu dong 1 lenh:
1. Goi ElevenLabs TTS (dung dung giong & pool cua Eris) -> WAV tung cau + duong lip-sync.
2. Ghi render_manifest.json va chay Godot 4 Movie Maker (--write-movie) render nen 3D Shader.
3. Render Eris Live2D (eris_witch.moc3) nen trong suot khop lip-sync + bieu cam (co cuoi nhe / yan_warning).
4. Ghep lop 3D Godot + lop Eris RGBA + giong ElevenLabs (+ nen am dark ambient nhe) -> MP4 hoan chinh!
"""
from __future__ import annotations

import io
import json
import math
import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

GODOT_EXE = Path(r"D:\Application\Godot_v4.7.2-stable_mono_win64\Godot_v4.7.2-stable_mono_win64_console.exe")
MODEL_JSON = ROOT / "src" / "assets" / "live2d" / "eris_witch" / "eris_witch.model3.json"
MANIFEST_PATH = ROOT / "src" / "studio" / "render_manifest.json"
DEFAULT_OUTPUT = ROOT / "exports" / "eris_ep01_machiavelli.mp4"

FPS = 30
VIDEO_W = 1280
VIDEO_H = 720
LIVE2D_W = 760
LIVE2D_H = 720
SAMPLE_RATE = 24000
CACHE_DIR = ROOT / "exports" / "cache" / "ep01"
CACHED_WAV = CACHE_DIR / "voice_mix.wav"
CACHED_TIMELINE = CACHE_DIR / "timeline.json"

# Kich ban tap 1: Thuc dung + toi tam + cuoi khe / yan_warning
EPISODE_01_BEATS: list[dict[str, Any]] = [
    {
        "id": "01_rain_abyss",
        "emotion": "lazy_deadpan",
        "speech": "[chuckles softly] Bạn tự hào vì mình là người tốt đúng không? Nghe cũng dễ thương đấy… nhưng hơi ngây thơ.",
        "subtitle": "\"Bạn tự hào vì mình là người tốt đúng không? Nghe cũng dễ thương đấy… nhưng hơi ngây thơ.\"",
        "board_tag": "TRIẾT HỌC THỰC DỤNG // TẬP 01",
        "board_title": "TẠI SAO NGƯỜI QUÁ TỐT HAY BỊ LỢI DỤNG?",
        "board_lines": [
            "• Góc nhìn: [color=#f2c25c]Niccolò Machiavelli[/color]",
            "• Không gian: Vực gương mưa & ánh trăng lạnh",
            "• Câu hỏi: Bạn đang [b]tốt thật[/b], hay chỉ đang [color=#ff6b8b]vô hại[/color]?",
        ],
        "pause_after": 0.65,
        "yan_mode": False,
        "smirk": 0.35,
    },
    {
        "id": "02_boundary_tension",
        "emotion": "skeptical",
        "speech": "Machiavelli từng nói thế này: khi bạn luôn cười rồi bảo không sao đâu, não người ta không thấy bạn bao dung đâu. Họ chỉ ghi nhận đúng một dòng: chi phí để làm tổn thương bạn… bằng không.",
        "subtitle": "\"Khi bạn luôn bảo 'không sao đâu', não người ta chỉ ghi nhận: chi phí làm tổn thương bạn = 0.\"",
        "board_tag": "LUẬT CHƠI NGẦM // BỨC TƯỜNG RANH GIỚI",
        "board_title": "CHI PHÍ LÀM ĐAU BẠN = 0",
        "board_lines": [
            "[color=#9ec5ff]Bạn nói:[/color] \"Không sao đâu, mình chịu được.\"",
            "[color=#f2c25c]Não họ ghi nhận:[/color] Vượt ranh giới không phải trả giá.",
            "→ Mỗi lần nhường là một vết nứt trên hàng rào.",
        ],
        "pause_after": 0.55,
        "yan_mode": False,
        "smirk": -0.15,
    },
    {
        "id": "03_slowmo_shatter",
        "emotion": "smirk_disdain",
        "speech": "[laughs softly] Thế nên đừng lạ khi kẻ ích kỷ luôn được nhường, còn người tử tế như bạn lại phải gánh phần thừa. Bạn tự tháo hết hàng rào… rồi trách người ta bước vào à?",
        "subtitle": "\"Heh… Bạn tự tháo hết hàng rào rồi trách người ta bước vào à?\"",
        "board_tag": "BULLET-TIME // RANH GIỚI SỤP ĐỔ",
        "board_title": "TỰ THÁO HÀNG RÀO",
        "board_lines": [
            "[color=#ff6b8b]• Vô hại:[/color] Không thể đáp trả → mặc nhiên bị giẫm.",
            "[color=#f2c25c]• Thiện lương thật:[/color] Có răng nanh nhưng chọn kiềm chế.",
            "→ Đừng tự đập tường rồi trách kẻ khác bước vào.",
        ],
        "pause_after": 0.65,
        "yan_mode": False,
        "smirk": 0.72,
    },
    {
        "id": "04_astrolabe_yan",
        "emotion": "yan_warning",
        "speech": "[whispers] Nghe kỹ này. [chuckles darkly] Lòng tốt chỉ đáng giá khi bạn đủ sức khiến kẻ khác phải trả giá… nhưng chọn không làm. Còn không, nó chỉ là sự ngoan ngoãn thôi.",
        "subtitle": "\"Lòng tốt chỉ đáng giá khi bạn đủ sức khiến kẻ khác phải trả giá… nhưng chọn không làm.\"",
        "board_tag": "CÂU CHỐT // ĐÓNG BĂNG THỜI GIAN",
        "board_title": "HÃY CÓ RĂNG NANH",
        "board_lines": [
            "[b]Lòng tốt chỉ đáng giá[/b] khi bạn đủ sức",
            "khiến kẻ khác [color=#ff4d79]phải trả giá[/color] — nhưng chọn không làm.",
            "",
            "[color=#cbb6ff]Còn không… nó chỉ là sự ngoan ngoãn thôi.[/color]",
        ],
        "pause_after": 0.75,
        "yan_mode": True,
        "smirk": 0.85,
    },
    {
        "id": "05_outro_eclipse",
        "emotion": "calm",
        "speech": "Đêm nay nghĩ thử đi. Bạn đang tốt thật… hay chỉ đang sợ bị ghét? [chuckles softly]",
        "subtitle": "\"Đêm nay nghĩ thử đi. Bạn đang tốt thật… hay chỉ đang sợ bị ghét?\"",
        "board_tag": "ERIS // TRIẾT HỌC 2 GIỜ SÁNG",
        "board_title": "ĐÊM NAY NGHĨ THỬ ĐI...",
        "board_lines": [
            "Bạn đang [color=#f2c25c]tốt thật[/color],",
            "hay chỉ đang [color=#ff6b8b]sợ bị ghét[/color]?",
            "",
            "[color=#9aa0b8]— Hẹn gặp lại ở tập sau.[/color]",
        ],
        "pause_after": 1.20,
        "yan_mode": False,
        "smirk": 0.45,
    },
]


def _wav_bytes_to_float_mono(wav_bytes: bytes, target_sr: int = SAMPLE_RATE) -> np.ndarray:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sw == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported sample width: {sw}")
    if nch > 1:
        data = data.reshape(-1, nch).mean(axis=1)
    if sr != target_sr and len(data) > 0:
        old_x = np.linspace(0.0, 1.0, len(data), endpoint=False)
        new_len = max(1, int(round(len(data) * target_sr / sr)))
        new_x = np.linspace(0.0, 1.0, new_len, endpoint=False)
        data = np.interp(new_x, old_x, data).astype(np.float32)
    return data


def _synthesize_all_beats(beats: list[dict[str, Any]]) -> tuple[np.ndarray, list[dict[str, Any]]]:
    from runtime.voice_player import default_model_id, default_voice_id, synthesize_elevenlabs_wav

    voice = default_voice_id()
    model = default_model_id()
    print(f"[StudioRender][1/4] ElevenLabs TTS | voice={voice} | model={model}", flush=True)

    chunks: list[np.ndarray] = []
    timeline: list[dict[str, Any]] = []
    cursor_sec = 0.0

    # 0.35s lead-in before Eris starts speaking
    lead_in = np.zeros(int(SAMPLE_RATE * 0.35), dtype=np.float32)
    chunks.append(lead_in)
    cursor_sec += 0.35

    for idx, beat in enumerate(beats):
        text = beat["speech"]
        print(f"  -> Synthesizing beat {idx + 1}/{len(beats)} ({beat['id']})...", flush=True)
        wav_bytes = synthesize_elevenlabs_wav(
            text=text,
            voice=voice,
            model=model,
            language_hint="vi",
        )
        samples = _wav_bytes_to_float_mono(wav_bytes, SAMPLE_RATE)
        pause = np.zeros(int(SAMPLE_RATE * float(beat.get("pause_after", 0.55))), dtype=np.float32)
        seg_audio = np.concatenate([samples, pause])
        seg_dur = len(seg_audio) / float(SAMPLE_RATE)
        if idx == 0:
            seg_dur += 0.35

        chunks.append(seg_audio)
        timeline.append(
            {
                **beat,
                "start_sec": 0.0 if idx == 0 else cursor_sec,
                "duration_sec": round(seg_dur, 3),
            }
        )
        cursor_sec = (0.0 if idx == 0 else cursor_sec) + seg_dur
        print(f"     OK ({seg_dur:.2f}s)", flush=True)

    full_voice = np.concatenate(chunks)
    # Add subtle dark gothic ambient drone underneath (-25 dB) so audio feels cinematic
    t = np.arange(len(full_voice), dtype=np.float32) / float(SAMPLE_RATE)
    drone = (
        0.55 * np.sin(2.0 * math.pi * 55.0 * t)
        + 0.30 * np.sin(2.0 * math.pi * 82.41 * t + 0.4)
        + 0.15 * np.sin(2.0 * math.pi * 110.0 * t + 0.3 * np.sin(2.0 * math.pi * 0.18 * t))
    )
    # Soft fade-in / fade-out on ambient bed
    env = np.ones_like(drone)
    fade_n = min(int(SAMPLE_RATE * 1.5), len(env) // 4)
    if fade_n > 0:
        env[:fade_n] = np.linspace(0.0, 1.0, fade_n)
        env[-fade_n:] = np.linspace(1.0, 0.0, fade_n)
    mixed = np.clip(full_voice + drone * env * 0.045, -0.98, 0.98)
    return mixed, timeline


def _compute_lipsync_envelope(samples: np.ndarray, total_frames: int) -> np.ndarray:
    spf = SAMPLE_RATE / float(FPS)
    raw = np.zeros(total_frames, dtype=np.float32)
    for f in range(total_frames):
        s0 = int(f * spf)
        s1 = min(len(samples), int((f + 1) * spf))
        if s1 > s0:
            seg = samples[s0:s1]
            rms = float(np.sqrt(np.mean(seg * seg)))
            # Subtract ambient drone floor (~0.03) and scale cleanly
            raw[f] = max(0.0, min(1.0, (rms - 0.032) * 5.2))
    # Smooth attack/release for natural Live2D jaw motion
    smooth = np.zeros_like(raw)
    cur = 0.0
    for f in range(total_frames):
        target = float(raw[f])
        alpha = 0.62 if target > cur else 0.34
        cur = cur + (target - cur) * alpha
        smooth[f] = cur
    return smooth


def _write_wav(path: Path, samples: np.ndarray) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())


def _synthesize_or_load_cached(beats: list[dict[str, Any]]) -> tuple[np.ndarray, list[dict[str, Any]]]:
    if CACHED_WAV.is_file() and CACHED_TIMELINE.is_file():
        print(f"[StudioRender][1/4] Reusing cached ElevenLabs audio (0 credits): {CACHED_WAV.name}", flush=True)
        samples = _wav_bytes_to_float_mono(CACHED_WAV.read_bytes(), SAMPLE_RATE)
        timeline = json.loads(CACHED_TIMELINE.read_text(encoding="utf-8"))
        return samples, timeline
    samples, timeline = _synthesize_all_beats(beats)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _write_wav(CACHED_WAV, samples)
    CACHED_TIMELINE.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    return samples, timeline


def _render_godot_3d_bg(timeline: list[dict[str, Any]], out_avi: Path) -> None:
    print(f"[StudioRender][2/4] Rendering Godot 3D Studio -> {out_avi.name}...", flush=True)
    manifest = {
        "render_mode": True,
        "show_subtitle": False,
        "beats": [
            {
                "duration_sec": b["duration_sec"],
                "subtitle": b["subtitle"],
                "emotion": b["emotion"],
                "board_tag": b["board_tag"],
                "board_title": b["board_title"],
                "board_lines": b["board_lines"],
            }
            for b in timeline
        ],
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        cmd = [
            str(GODOT_EXE),
            "--path",
            str(ROOT),
            "--resolution",
            f"{VIDEO_W}x{VIDEO_H}",
            "--fixed-fps",
            str(FPS),
            "--write-movie",
            str(out_avi),
            "res://src/studio/Studio3D.tscn",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if not out_avi.is_file() or out_avi.stat().st_size < 10_000:
            raise RuntimeError(
                f"Godot movie render failed (rc={res.returncode}):\n{res.stdout[-800:]}\n{res.stderr[-800:]}"
            )
        print(f"  -> Godot 3D AVI OK ({out_avi.stat().st_size / (1024 * 1024):.1f} MB)", flush=True)
    finally:
        try:
            MANIFEST_PATH.unlink(missing_ok=True)
        except Exception:
            pass


def _draw_top_subtitle(frame_bgr: np.ndarray, text: str, *, accent_bgr: tuple[int, int, int]) -> np.ndarray:
    """Draw crisp Vietnamese cinema subtitle ON TOP of Eris Live2D so it is never obscured."""
    from PIL import Image, ImageDraw, ImageFont

    if not text.strip():
        return frame_bgr
    h, w = frame_bgr.shape[:2]
    pil_img = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)).convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    font_path = r"C:\Windows\Fonts\segoeuib.ttf"
    if not os.path.isfile(font_path):
        font_path = r"C:\Windows\Fonts\arialbd.ttf"
    font = ImageFont.truetype(font_path, 25)

    # Simple word wrap to fit within 980px
    words = text.split()
    lines: list[str] = []
    cur = ""
    for word in words:
        test = (cur + " " + word).strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= 980 or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)

    line_h = 34
    pad_x, pad_y = 28, 16
    box_h = len(lines) * line_h + pad_y * 2
    box_w = min(1060, max(draw.textbbox((0, 0), ln, font=font)[2] for ln in lines) + pad_x * 2)
    x0 = (w - box_w) // 2
    y0 = h - box_h - 24
    x1 = x0 + box_w
    y1 = y0 + box_h

    draw.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=(10, 10, 18, 205), outline=(228, 180, 92, 145), width=2)
    accent_rgb = (accent_bgr[2], accent_bgr[1], accent_bgr[0], 220)
    draw.rectangle([x0 + 18, y0, x1 - 18, y0 + 3], fill=accent_rgb)

    for i, ln in enumerate(lines):
        bbox = draw.textbbox((0, 0), ln, font=font)
        tw = bbox[2] - bbox[0]
        tx = (w - tw) // 2
        ty = y0 + pad_y + i * line_h
        draw.text((tx + 1, ty + 2), ln, font=font, fill=(0, 0, 0, 210))
        draw.text((tx, ty), ln, font=font, fill=(248, 245, 236, 255))

    composed = Image.alpha_composite(pil_img, overlay).convert("RGB")
    return cv2.cvtColor(np.array(composed), cv2.COLOR_RGB2BGR)


def _render_live2d_and_composite(
    godot_avi: Path,
    audio_wav: Path,
    timeline: list[dict[str, Any]],
    mouth_env: np.ndarray,
    output_mp4: Path,
) -> None:
    import glfw
    import imageio_ffmpeg
    import live2d.v3 as live2d
    from OpenGL.GL import GL_RGBA, GL_UNSIGNED_BYTE, glReadPixels, glViewport

    print("[StudioRender][3/4] Initializing Eris Live2D (eris_witch.moc3) & compositing...", flush=True)
    cap = cv2.VideoCapture(str(godot_avi))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open Godot movie: {godot_avi}")

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_cmd = [
        ffmpeg_exe,
        "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "bgr24",
        "-s", f"{VIDEO_W}x{VIDEO_H}",
        "-r", str(FPS),
        "-i", "-",
        "-i", str(audio_wav),
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        str(output_mp4),
    ]
    ff_proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    if not glfw.init():
        raise RuntimeError("GLFW init failed")

    window = None
    try:
        glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
        glfw.window_hint(glfw.TRANSPARENT_FRAMEBUFFER, glfw.TRUE)
        glfw.window_hint(glfw.RESIZABLE, glfw.FALSE)
        window = glfw.create_window(LIVE2D_W, LIVE2D_H, "ErisOffscreen", None, None)
        if not window:
            raise RuntimeError("Could not create offscreen GLFW window")
        glfw.make_context_current(window)

        live2d.init()
        live2d.glInit()
        model = live2d.LAppModel()
        model.LoadModelJson(str(MODEL_JSON))
        glViewport(0, 0, LIVE2D_W, LIVE2D_H)
        model.Resize(LIVE2D_W, LIVE2D_H)
        cur_scale = 2.02
        cur_offset_y = -0.78
        model.SetScale(cur_scale)
        model.SetOffset(0.0, cur_offset_y)
        model.SetAutoBlinkEnable(False)
        model.SetAutoBreathEnable(True)

        # Build parameter index map for fast per-frame updates
        param_count = model.GetParameterCount()
        param_ids: set[str] = set()
        for i in range(param_count):
            p = model.GetParameter(i)
            pid = getattr(p, "id", None) or getattr(p, "Id", None)
            if pid:
                param_ids.add(str(pid))

        def set_param(name: str, val: float) -> None:
            if name in param_ids:
                try:
                    model.SetParameterValue(name, float(val), 1.0)
                except Exception:
                    pass

        total_frames = len(mouth_env)
        last_beat_idx = -1
        last_bg = np.zeros((VIDEO_H, VIDEO_W, 3), dtype=np.uint8)
        x_off = VIDEO_W - LIVE2D_W + 70  # Bust-up framing cleanly on right half

        for f in range(total_frames):
            ret, bg_bgr = cap.read()
            if ret and bg_bgr is not None:
                if bg_bgr.shape[1] != VIDEO_W or bg_bgr.shape[0] != VIDEO_H:
                    bg_bgr = cv2.resize(bg_bgr, (VIDEO_W, VIDEO_H))
                last_bg = bg_bgr
            else:
                bg_bgr = last_bg.copy()

            t_sec = f / float(FPS)
            beat_idx = 0
            for idx, b in enumerate(timeline):
                if t_sec >= b["start_sec"]:
                    beat_idx = idx
            beat = timeline[beat_idx]

            if beat_idx != last_beat_idx:
                last_beat_idx = beat_idx
                try:
                    model.SetExpression(str(beat["emotion"]))
                except Exception:
                    pass

            # Smooth anime Bust-Shot (2.02) -> Intense Yandere Close-Up (2.46)
            tgt_scale = 2.46 if beat.get("yan_mode") else 2.02
            tgt_offset_y = -1.04 if beat.get("yan_mode") else -0.78
            cur_scale += (tgt_scale - cur_scale) * 0.08
            cur_offset_y += (tgt_offset_y - cur_offset_y) * 0.08
            model.SetScale(cur_scale)
            model.SetOffset(0.0, cur_offset_y)

            live2d.clearBuffer(0.0, 0.0, 0.0, 0.0)
            model.Update()

            # Natural idle sway + subtle dark-charisma head tilt + blink + lip-sync
            mouth = float(mouth_env[f])
            smirk = float(beat.get("smirk", 0.2))
            yan = bool(beat.get("yan_mode", False))

            # Organic blink every ~3.8s (skip during yan stare)
            blink_cycle = t_sec % 3.8
            eye_open = 1.0
            if not yan and 3.55 <= blink_cycle <= 3.72:
                eye_open = max(0.05, 1.0 - math.sin((blink_cycle - 3.55) / 0.17 * math.pi))
            elif yan:
                eye_open = 0.88  # Intense half-lidded yandere stare

            set_param("ParamAngleX", math.sin(t_sec * 0.85) * 6.5 + (4.0 if yan else -3.5))
            set_param("ParamAngleY", math.cos(t_sec * 0.65) * 3.5 + (-5.0 if yan else 1.0))
            set_param("ParamAngleZ", math.sin(t_sec * 0.52) * 3.8 + (-6.5 if yan else 0.0))
            set_param("ParamBodyAngleX", math.sin(t_sec * 0.55) * 2.4)
            set_param("ParamEyeLOpen", eye_open)
            set_param("ParamEyeROpen", eye_open)
            set_param("ParamEyeBallX", -0.18 + math.sin(t_sec * 0.4) * 0.08)
            set_param("ParamEyeBallY", 0.08 if yan else 0.0)
            if yan:
                set_param("ParamEyeHighlight", 0.0)  # Darkened yandere eyes!
                set_param("ParamCheek", 0.35)
                set_param("ParamBrowLAngle", -0.45)
                set_param("ParamBrowRAngle", -0.45)
            else:
                set_param("ParamEyeHighlight", 1.0)
                set_param("ParamCheek", 0.15 if smirk > 0.5 else 0.0)

            set_param("ParamMouthOpenY", mouth)
            set_param("ParamMouthForm", smirk)

            model.Draw()
            raw_rgba = glReadPixels(0, 0, LIVE2D_W, LIVE2D_H, GL_RGBA, GL_UNSIGNED_BYTE)
            rgba = np.frombuffer(raw_rgba, dtype=np.uint8).reshape(LIVE2D_H, LIVE2D_W, 4)
            rgba = np.flipud(rgba)

            # Alpha-composite Eris onto the right side of the Godot 3D frame
            frame = bg_bgr.copy()
            x0 = max(0, x_off)
            x1 = min(VIDEO_W, x_off + LIVE2D_W)
            src_x0 = x0 - x_off
            src_x1 = src_x0 + (x1 - x0)

            fg_rgb = rgba[:, src_x0:src_x1, :3]
            fg_bgr = fg_rgb[:, :, ::-1].astype(np.float32)
            # Subtle ambient mood tint so Eris blends into the 3D lighting
            if yan:
                fg_bgr[:, :, 0] *= 1.04  # violet/blue tint
                fg_bgr[:, :, 2] *= 1.06  # crimson rim feel
                fg_bgr[:, :, 1] *= 0.94
            else:
                fg_bgr[:, :, 0] *= 1.02
                fg_bgr[:, :, 2] *= 1.01

            alpha = (rgba[:, src_x0:src_x1, 3:4].astype(np.float32)) / 255.0
            roi = frame[:, x0:x1, :].astype(np.float32)
            blended = fg_bgr * alpha + roi * (1.0 - alpha)
            frame[:, x0:x1, :] = np.clip(blended, 0, 255).astype(np.uint8)
            accent = (108, 42, 245) if yan else (92, 180, 235)
            frame = _draw_top_subtitle(frame, str(beat.get("subtitle", "")), accent_bgr=accent)

            assert ff_proc.stdin is not None
            ff_proc.stdin.write(frame.tobytes())

            if (f + 1) % 150 == 0 or f + 1 == total_frames:
                print(f"  -> Composited {f + 1}/{total_frames} frames...", flush=True)

        assert ff_proc.stdin is not None
        ff_proc.stdin.close()
        stderr_out = ff_proc.stderr.read().decode("utf-8", errors="replace") if ff_proc.stderr else ""
        rc = ff_proc.wait(timeout=120)
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed (rc={rc}):\n{stderr_out[-800:]}")
        print(f"[StudioRender][4/4] DONE! Video saved to: {output_mp4}", flush=True)
    finally:
        cap.release()
        try:
            live2d.dispose()
        except Exception:
            pass
        if window is not None:
            try:
                glfw.destroy_window(window)
            except Exception:
                pass
        glfw.terminate()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="eris_studio_") as tmpdir:
        tmp = Path(tmpdir)
        audio_samples, timeline = _synthesize_or_load_cached(EPISODE_01_BEATS)
        total_sec = len(audio_samples) / float(SAMPLE_RATE)
        total_frames = int(math.ceil(total_sec * FPS))
        print(f"  -> Total audio: {total_sec:.2f}s ({total_frames} frames @ {FPS}fps)", flush=True)

        audio_wav = tmp / "voice_mix.wav"
        _write_wav(audio_wav, audio_samples)
        mouth_env = _compute_lipsync_envelope(audio_samples, total_frames)

        godot_avi = tmp / "godot_3d_bg.avi"
        _render_godot_3d_bg(timeline, godot_avi)

        _render_live2d_and_composite(
            godot_avi=godot_avi,
            audio_wav=audio_wav,
            timeline=timeline,
            mouth_env=mouth_env,
            output_mp4=DEFAULT_OUTPUT,
        )


if __name__ == "__main__":
    main()
