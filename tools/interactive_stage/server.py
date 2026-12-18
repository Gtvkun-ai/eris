# -*- coding: utf-8 -*-
"""Eris Interactive Stage — MCP Stdio Server + Localhost SSE Holographic Panel.

Provides MCP tools for Eris / Gemini Worker to launch and drive real-time interactive
math & physics simulations (pendulum, projectile, wave, function_plot, or custom_html)
while Eris explains and asks Socratic follow-up questions.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import secrets
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

UI_DIR = Path(__file__).resolve().parent / "ui"
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = WORKSPACE_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from runtime.lab_world import WORLDS, measurement  # noqa: E402
from runtime.study_orchestrator.lesson import run_lesson  # noqa: E402
from runtime.study_orchestrator.conductor import encode_voice_brief  # noqa: E402
from runtime.study_orchestrator.doc_ingestor import pdf_page_count  # noqa: E402
from runtime.study_orchestrator import (  # noqa: E402
    MultiSourceSynthesizer,
    StudyBackgroundManager,
    StudyBlackboard,
    StudyConductor,
    StudyWorkerPipeline,
    find_quote_page_in_pdf,
    ingest_document,
    split_raw_sources,
)

SAMPLE_STUDY_DOC = WORKSPACE_ROOT / "data" / "study_samples" / "pldc_sample.md"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.getenv("ERIS_STAGE_PORT", "5188"))
ERIS_BACKEND_HOST = os.getenv("ERIS_BACKEND_HOST", "127.0.0.1")
ERIS_BACKEND_PORT = int(os.getenv("ERIS_BACKEND_PORT", "4243"))


def emit_stage_wakeup(
    event: str,
    summary: str,
    *,
    detail: dict[str, Any] | None = None,
    packet_type: str = "stage_event",
) -> bool:
    """Send a tiny UDP event to eris_core (port 4243) so Eris reacts cleanly on Stage/Worker actions."""
    if os.getenv("ERIS_STAGE_NO_WAKEUP", "").strip() in {"1", "true", "yes"}:
        return False
    payload = {
        "type": str(packet_type),
        "event": str(event),
        "summary": str(summary)[:320],
        "detail": detail or {},
        "ts": round(time.time(), 3),
    }
    try:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(data, (ERIS_BACKEND_HOST, ERIS_BACKEND_PORT))
        return True
    except OSError:
        return False


def _stage_data_root() -> Path:
    """Keep mutable state separate from the source tree in isolated MCP runs."""
    return Path(os.getenv("ERIS_STAGE_DATA_ROOT") or WORKSPACE_ROOT)


def _trace(lab: dict, scene: str, kind: str, **fields: Any) -> None:
    """Only allowlisted lab data. Never record chat, PDF text or raw POST bodies."""
    record = {"ts": time.time(), "run": lab["run"], "scene": scene, "kind": kind, **fields}
    directory = Path(os.getenv("ERIS_STAGE_TRACE_DIR") or _stage_data_root() / "logs")
    path = directory / time.strftime("lab_events_%Y%m%d.jsonl")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError as exc:
        print(f"[Lab] Trace unavailable: {exc}", file=sys.stderr)


LAB_ACTIONS = {k: world.actions for k, world in WORLDS.items()}
LAB_TARGETS = {k: world.targets for k, world in WORLDS.items()}
LAB_BOUNDS = {k: world.bounds for k, world in WORLDS.items()}
LAB_COMMON = ("pause", "resume", "reset", "undo")
LAB_HAND = ("point", "grab", "move", "place", "release", "cancel")
LAB_RESULTS = ("done", "taken", "missing", "blocked", "cancelled", "empty", "timeout", "changed")


def _lab_number(value: Any) -> bool:
    return type(value) in (float, int) and -1e6 <= value <= 1e6


def _lab_command(scene: str, action: str, target: str, x: Any, y: Any) -> dict[str, Any] | None:
    """Only accept known objects and bounded, scene-local coordinates from the model."""
    if action not in LAB_ACTIONS[scene] + LAB_COMMON + LAB_HAND:
        return None
    cmd: dict[str, Any] = {"action": action}
    if target:
        if target not in LAB_TARGETS[scene]:
            return None
        if action == "cut":
            if not target.startswith("joint_"):
                return None
        elif action not in ("point", "grab", "move", "place", "release"):
            return None
        elif action != "point" and (target == "planet" or target.startswith("joint_")):
            return None
        cmd["target"] = target
    elif action in ("point", "grab", "place"):
        return None
    if action in ("place", "move"):
        if scene == "collision" and y is None:
            y = 0
        xmax, ymin, ymax = LAB_BOUNDS[scene]
        if not _lab_number(x) or not _lab_number(y) or not (-xmax <= x <= xmax and ymin <= y <= ymax):
            return None
        if scene == "orbit" and not 38**2 <= x*x + y*y <= 500**2:
            return None
        cmd.update(x=x, y=y)
    elif x is not None or y is not None:
        return None
    return cmd


def _lab_view(scene: str, view: Any) -> dict[str, Any] | None:
    """Validate all browser data before including it in a voice prompt."""
    if not isinstance(view, dict) or not isinstance(view.get("objects"), dict):
        return None
    names = LAB_TARGETS[scene]
    objects = view["objects"]

    def point(value: Any) -> bool:
        return isinstance(value, list) and len(value) == 2 and all(_lab_number(n) for n in value)

    if len(objects) > len(names) or any(k not in names or not point(v) for k, v in objects.items()):
        return None
    result = {"objects": objects}
    for key in ("user", "eris"):
        actor = view.get(key)
        if not isinstance(actor, dict) or (actor.get("xy") is not None and not point(actor["xy"])):
            return None
        for field in ("hover", "holding"):
            name = actor.get(field)
            if name is not None and (not isinstance(name, str) or name not in objects):
                return None
        result[key] = {k: actor.get(k) for k in ("xy", "hover", "holding")}
    return result


SCENE_DEFAULTS: dict[str, dict[str, Any]] = {
    "wrecking_ball": {
        "title": "Một cú phá tường",
        "subtitle": "Kéo tạ sang trái rồi thả · Làm lệch 12 trong 24 viên gạch",
        "params": {},
    },
    "bridge": {
        "title": "Cầu qua thung lũng",
        "subtitle": "Kéo thùng gỗ hoặc bấm vào một đốt cầu để tháo khớp.",
        "params": {},
    },
    "orbit": {
        "title": "Quỹ đạo vệ tinh",
        "subtitle": "Kéo vệ tinh sang vị trí mới hoặc thử tắt lực hút.",
        "params": {},
    },
    "collision": {
        "title": "Va chạm trên đường ray",
        "subtitle": "Thay khối lượng xe B, chọn kiểu va chạm rồi phóng xe A.",
        "params": {},
    },
    "pendulum": {
        "title": "Con lắc đơn · Dao động điều hòa",
        "subtitle": "Kéo trực tiếp quả nặng hoặc chỉnh chiều dài dây L, gia tốc trọng trường g",
        "params": {
            "length": 1.6,
            "gravity": 9.81,
            "angle_deg": 35.0,
            "damping": 0.008,
            "mass": 1.0,
            "show_vectors": True,
            "show_trail": True,
            "paused": False,
        },
    },
    "projectile": {
        "title": "Chuyển động ném xiên · Quỹ đạo Parabol",
        "subtitle": "Thay đổi vận tốc đầu v₀ và góc ném θ để quan sát tầm xa & độ cao cực đại",
        "params": {
            "speed": 26.0,
            "angle_deg": 45.0,
            "gravity": 9.81,
            "height": 0.0,
            "show_vectors": True,
            "paused": False,
        },
    },
    "wave": {
        "title": "Giao thoa & Tổng hợp sóng điều hòa",
        "subtitle": "Quan sát hai sóng thành phần y₁, y₂ và sóng tổng hợp y = y₁ + y₂ theo thời gian thực",
        "params": {
            "amp1": 1.0,
            "freq1": 1.2,
            "amp2": 0.8,
            "freq2": 1.8,
            "phase_deg": 0.0,
            "speed": 1.0,
            "paused": False,
        },
    },
    "function_plot": {
        "title": "Đồ thị hàm số & Tiếp tuyến trực quan",
        "subtitle": "Kéo điểm x₀ trên trục hoành để xem đạo hàm f'(x₀) và đường tiếp tuyến thay đổi",
        "params": {
            "expression": "sin(x) + 0.35*x",
            "x0": 1.2,
            "xmin": -6.0,
            "xmax": 6.0,
            "show_tangent": True,
            "show_derivative": True,
        },
    },
}

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "lab_action",
        "description": (
            "Điều khiển thí nghiệm đã mở bằng stage_show. Đọc lab_state.world cho luật, mục tiêu, hành động theo cảnh. "
            "Orbit dùng boost/brake (±20%), "
            "gravity_off/gravity_on, rescue. Collision dùng heavy/equal, elastic/inelastic, launch. "
            "point, grab dùng target trong view.objects. place nhấc, di chuyển và thả target ở x,y. "
            "move di chuyển vật đang giữ. release thả. cancel dừng tay Eris. Chờ lab_state.receipt."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": [*LAB_COMMON, *LAB_HAND, *(a for group in LAB_ACTIONS.values() for a in group)]},
                "target": {"type": "string", "enum": [name for group in LAB_TARGETS.values() for name in group]},
                "x": {"type": "number", "description": "Tọa độ ngang trong mô phỏng, dương sang phải."},
                "y": {"type": "number", "description": "Tọa độ dọc trong mô phỏng, dương xuống dưới."},
                "run": {"type": "string", "description": "Mã thí nghiệm hiện tại từ lab_state."},
            },
            "required": ["action"],
        },
    },
    {
        "name": "lab_state",
        "description": "Đọc số đo gần nhất, lệnh đang chờ và hành động của người dùng trong thí nghiệm.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "stage_show",
        "description": (
            "Hiện bảng tương tác nổi (Eris Interactive Stage) với mô phỏng Toán/Vật lý thời gian thực "
            "hoặc HTML/Canvas tùy chỉnh. Tự động mở cửa sổ nổi nếu chưa mở."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scene": {
                    "type": "string",
                    "enum": [*SCENE_DEFAULTS, "custom_html"],
                    "description": "Loại mô phỏng có sẵn hoặc 'custom_html' cho bài tùy biến.",
                },
                "title": {"type": "string", "description": "Tiêu đề ngắn gọn trên HUD."},
                "subtitle": {"type": "string", "description": "Mô tả / công thức ngắn hiển thị dưới tiêu đề."},
                "params": {
                    "type": "object",
                    "description": (
                        "Tham số khởi tạo: pendulum(length, gravity, angle_deg, damping, show_vectors, show_trail), "
                        "projectile(speed, angle_deg, gravity, height), wave(amp1, freq1, amp2, freq2, phase_deg), "
                        "function_plot(expression, x0, xmin, xmax, show_tangent, show_derivative)."
                    ),
                },
                "custom_html": {
                    "type": "string",
                    "description": "Chỉ dùng khi scene='custom_html': đoạn HTML5/Canvas/SVG chạy trong iframe sandbox.",
                },
                "question": {
                    "type": "string",
                    "description": "Câu hỏi vấn đáp tùy chọn hiện ngay trên thanh Socratic HUD.",
                },
                "choices": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách 2-4 lựa chọn trả lời nhanh (tùy chọn).",
                },
                "hint": {"type": "string", "description": "Gợi ý nhỏ cho người học (tùy chọn)."},
            },
            "required": ["scene"],
        },
    },
    {
        "name": "stage_update",
        "description": (
            "Cập nhật mượt tham số của mô phỏng đang chạy (không reload trang), "
            "ví dụ đổi chiều dài dây con lắc, góc ném, hay điểm x₀ trong lúc Eris đang giảng."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "params": {"type": "object", "description": "Các cặp key/value cần cập nhật vào mô phỏng hiện tại."},
                "title": {"type": "string"},
                "subtitle": {"type": "string"},
            },
            "required": ["params"],
        },
    },
    {
        "name": "stage_ask",
        "description": (
            "Hiển thị câu hỏi vấn đáp / thử thách tương tác ngay trên thanh HUD của Stage "
            "để người dùng trả lời hoặc tự kéo thông số kiểm chứng."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "Câu hỏi vấn đáp ngắn gọn."},
                "choices": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Các phương án chọn nhanh (tùy chọn).",
                },
                "hint": {"type": "string", "description": "Gợi ý (ẩn sau nút Gợi ý)."},
                "target_param": {"type": "string", "description": "Tên tham số khuyến khích người dùng tự kéo thử."},
            },
            "required": ["question"],
        },
    },
    {
        "name": "stage_state",
        "description": (
            "Đọc trạng thái hiện tại của Stage và các tương tác gần nhất của người dùng "
            "(tham số người dùng vừa kéo, đáp án vừa chọn) để Eris vấn đáp tiếp theo đúng ngữ cảnh."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "clear_events": {
                    "type": "boolean",
                    "description": "Nếu true, xóa hàng đợi sự kiện tương tác sau khi đọc.",
                }
            },
        },
    },
    {
        "name": "stage_hide",
        "description": "Thu gọn / chuyển Stage về trạng thái chờ khi kết thúc phần minh họa.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "study_load_doc",
        "description": (
            "Nạp tài liệu (.md, .txt, .pdf, .docx hoặc văn bản thô) vào Eris Study Board, "
            "băm theo từng dòng (Document Spotlight), kích hoạt Gemini Worker biên dịch lộ trình & sổ tay sống theo mục tiêu."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path_or_text": {"type": "string", "description": "Đường dẫn file hoặc nội dung markdown/text."},
                "title": {"type": "string", "description": "Tiêu đề tài liệu (tùy chọn)."},
                "start_page": {"type": "integer", "description": "Trang bắt đầu nếu nạp 1 chương của file PDF dày."},
                "end_page": {"type": "integer", "description": "Trang kết thúc nếu nạp 1 chương của file PDF dày."},
                "goal_mode": {
                    "type": "string",
                    "enum": ["exam_cram", "deep_mastery", "quick_drill"],
                    "description": "Chế độ học: exam_cram (thi gấp), deep_mastery (hiểu sâu), quick_drill (ôn nhanh).",
                },
            },
            "required": ["path_or_text"],
        },
    },
    {
        "name": "study_spotlight",
        "description": "Chiếu Spotlight phát sáng đúng dòng `anchor_id` trên Study Board để ép người học đọc trước khi giảng.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "anchor_id": {"type": "string", "description": "Mã dòng (vd: p1_l004)."},
                "note": {"type": "string", "description": "Lời dẫn ngắn hiện trên thanh banner spotlight."},
                "step": {"type": "string", "enum": ["spotlight_read", "explain", "drill", "patch_note"]},
            },
            "required": ["anchor_id"],
        },
    },
    {
        "name": "study_drill",
        "description": "Bật bài tập ráp tay (Active Recall) kèm thang điểm rubric ngay trên Study Board để người học tự gõ trả lời.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "Đề bài ráp tay ngắn."},
                "rubric": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách các ý bắt buộc để Worker chấm điểm và vá lỗi.",
                },
                "hint": {"type": "string"},
                "anchor_id": {"type": "string"},
            },
            "required": ["question"],
        },
    },
    {
        "name": "study_patch_note",
        "description": "Vá trực tiếp 1 thẻ tri thức (rule, trap, gap_fix, summary) vào Sổ tay sống trên màn hình.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "content": {"type": "string"},
                "tag": {"type": "string", "enum": ["rule", "trap", "gap_fix", "summary"]},
                "anchor_id": {"type": "string"},
            },
            "required": ["title", "content"],
        },
    },
    {
        "name": "study_turn",
        "description": "Resolve a lesson intent using the current PDF, learner evidence and Desk receipt.",
        "inputSchema": {
            "type": "object",
            "required": ["token"],
            "properties": {
                "token": {"type": "string"}, "intent": {"type": "string"},
                "concept": {"type": "string"}, "source_term": {"type": "string"},
                "example": {"type": "object"}, "question": {"type": "string"},
                "rubric": {"type": "array", "items": {"type": "string"}},
                "observations": {"type": "array", "items": {"type": "object"}},
                "contract": {"type": "object"},
            },
        },
    },
    {
        "name": "study_brief",
        "description": (
            "Lấy gói tóm tắt siêu gọn (<2.4 KB) từ Shared Blackboard cho DeepSeek Voice: "
            "dòng đang spotlight, người dùng đã đọc đúng dòng chưa, lỗi hay vấp gần nhất và bước sư phạm tiếp theo."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "study_synthesize_sources",
        "description": (
            "Đọc nhiều nguồn cùng lúc (URL mở, file PDF/DOCX/MD/TXT local, hoặc ghi chú), "
            "kiểm chứng độ tin cậy từng nguồn và chạy tổng hợp 2 nhịp (Gemini Worker) thành 1 bài báo cáo nén "
            "có trích dẫn [1]..[n] nạp thẳng vào Study Board."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Chủ đề hoặc câu hỏi cần thông tư tưởng."},
                "sources": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách URL, đường dẫn file local, hoặc đoạn ghi chú.",
                },
                "goal_mode": {
                    "type": "string",
                    "enum": ["deep_mastery", "exam_cram", "quick_drill"],
                },
            },
            "required": ["topic", "sources"],
        },
    },
    {
        "name": "study_from_clipboard",
        "description": (
            "Zero-Click: Tự động đọc nội dung người dùng vừa Ctrl+C từ clipboard Windows "
            "(danh sách URL, đường dẫn file PDF/DOCX/MD, hoặc đoạn ghi chú), tổng hợp 2 nhịp "
            "và tự bung Study Board đậu gọn bên cạnh Live2D."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Chủ đề ngắn gọn (tùy chọn)."},
                "goal_mode": {
                    "type": "string",
                    "enum": ["deep_mastery", "exam_cram", "quick_drill"],
                },
            },
        },
    },
    {
        "name": "study_dispatch_triage",
        "description": (
            "NON-BLOCKING Dual-Brain: Đẩy file dày (vd PDF 400 trang) cho Worker chạy nền lọc cấu trúc, "
            "phân 3 tầng (10% Lõi bản chất / 20% Bản đồ / 70% Tra cứu) và tự tạo file sổ tay `.md` trên máy. "
            "Trả về NGAY LẬP TỨC để Eris trò chuyện, hỏi han mục tiêu và lên kế hoạch cùng người dùng không bị khựng!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path_or_text": {"type": "string", "description": "Đường dẫn file PDF/DOCX/MD dày hoặc văn bản."},
                "title": {"type": "string", "description": "Tiêu đề gọn (tùy chọn)."},
            },
            "required": ["path_or_text"],
        },
    },
    {
        "name": "study_update_contract",
        "description": (
            "Cập nhật Hợp đồng học tập (mục đích, hạn thi/phỏng vấn, nền tảng hiện có, năng lượng, chương ưu tiên) "
            "trong lúc đang trò chuyện với người dùng để điều chỉnh độ sâu và tự đồng bộ vào file `.md` sổ tay."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "purpose": {"type": "string", "description": "Mục tiêu thực tế (vd: phỏng vấn thực tập, thi cuối kỳ mở sách, hiểu sâu làm dự án)."},
                "deadline": {"type": "string", "description": "Hạn chót hoặc nhịp học mong muốn."},
                "prior_level": {"type": "string", "description": "Trình độ nền hiện có của người học."},
                "energy": {"type": "string", "enum": ["overwhelmed", "tired", "normal", "focused"]},
                "focus_chapters": {"type": "array", "items": {"type": "string"}, "description": "Các chương/chủ đề ưu tiên."},
            },
        },
    },
    {
        "name": "study_progress_topic",
        "description": (
            "Cập nhật tiến độ 1 cục lõi 10% (discussing/understood), lưu lại cách hiểu bằng chính lời người học vào file `.md`, "
            "và TỰ ĐỘNG kích hoạt Rolling Prefetch đọc sẵn cục lõi kế tiếp ở hậu trường (độ trễ = 0)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic_id": {"type": "string", "description": "Mã cục lõi (vd: core_1, core_2)."},
                "status": {"type": "string", "enum": ["discussing", "understood", "pending"]},
                "user_own_words": {"type": "string", "description": "Cách người học tự diễn giải lại bằng lời của họ để lưu vào sổ tay sống."},
            },
            "required": ["topic_id"],
        },
    },
    {
        "name": "study_dispatch_scout",
        "description": (
            "NON-BLOCKING Trinh sát chạy ngầm: Gọi Gemini lập KHUNG XƯƠNG RIÊNG (3–5 mốc + số trang + chỗ nên bỏ qua) "
            "cho bất kỳ chương/khoảng trang/góc nhìn nào. Không hiện rối lên UI — chỉ bơm ngầm vào não Eris (`active_skeleton`) "
            "để Eris tự bàn với người học và tự lật Desk hộ họ."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "description": "Tên chương hoặc chủ đề muốn dò (vd: 'Ch.6 Spring Framework'). Bỏ trống để dò chương hiện tại."},
                "start_page": {"type": "integer", "description": "Trang bắt đầu (tùy chọn)."},
                "end_page": {"type": "integer", "description": "Trang kết thúc (tùy chọn)."},
                "angle": {"type": "string", "description": "Góc nhìn lọc (vd: 'phỏng vấn', 'ôn thi gấp', 'hiểu bản chất')."},
            },
        },
    },
    {
        "name": "study_consume_inbox",
        "description": "Đọc và đánh dấu đã tiếp nhận các mốc mới Worker vừa đẩy vào Ready Inbox.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "desk_open_pdf",
        "description": (
            "Bung cửa sổ Eris Focus Desk thẳng lên trước mặt người dùng, mở chính file PDF gốc bằng PDF.js, "
            "lật tới đúng số trang `page` và tùy chọn quét vệt dạ quang lên câu `highlight_quote`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Đường dẫn file PDF (bỏ trống để dùng file đang mở)."},
                "page": {"type": "integer", "description": "Số trang cần mở (vd: 173)."},
                "highlight_quote": {"type": "string", "description": "Đoạn chữ thật trên trang PDF cần quét dạ quang."},
                "highlight_label": {"type": "string", "description": "Nhãn ngắn gắn cạnh vệt dạ quang (tùy chọn)."},
                "wait_render": {"type": "boolean"},
            },
        },
    },
    {
        "name": "desk_highlight",
        "description": "Lật trang PDF (nếu cần) và quét vệt dạ quang phát sáng lên đúng câu chữ thật trên trang PDF.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "page": {"type": "integer"},
                "quote": {"type": "string", "description": "Đoạn chữ thật cần bôi sáng trên trang PDF."},
                "label": {"type": "string"},
                "wait_render": {"type": "boolean"},
            },
            "required": ["quote"],
        },
    },
    {
        "name": "desk_show_concept",
        "description": (
            "Chuyển mượt cửa sổ Focus Desk sang tab 'Kiến thức nền' và hiện ĐÚNG 1 thẻ giải thích/bảng so sánh "
            "sạch đẹp khớp với điều Eris đang giảng (không ném cả rổ 27 dòng)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "markdown": {"type": "string", "description": "Nội dung Markdown gọn đẹp (gồm bản chất, ví dụ, bảng nhỏ nếu cần)."},
                "kicker": {"type": "string", "description": "Nhãn nhỏ phía trên (vd: CH.6 · SPRING IOC)."},
                "trap": {"type": "string", "description": "Cảnh báo bẫy phỏng vấn / bẫy thi (tùy chọn)."},
                "question": {"type": "string", "description": "1 câu hỏi mở nhẹ cho người học (tùy chọn)."},
            },
            "required": ["title", "markdown"],
        },
    },
    {
        "name": "desk_switch_tab",
        "description": "Tự chuyển tab qua lại hộ người dùng như người thật đang lật giấy (pdf | concept | notebook | lab).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tab": {"type": "string", "enum": ["pdf", "concept", "notebook", "lab"]},
            },
            "required": ["tab"],
        },
    },
]


class StageHub:
    """Thread-safe state store and SSE broadcaster for the Interactive Stage."""

    def __init__(self, *, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, auto_launch: bool = True) -> None:
        self.host = host
        self.port = port
        self.auto_launch = auto_launch and os.getenv("ERIS_STAGE_NO_AUTOLAUNCH", "").strip() not in {"1", "true", "yes"}
        self._lock = threading.Lock()
        self._clients: list[queue.Queue[str]] = []
        self._last_launch_ts = 0.0
        self._revision = 1
        default = SCENE_DEFAULTS["pendulum"]
        self._state: dict[str, Any] = {
            "revision": self._revision,
            "visible": True,
            "scene": "pendulum",
            "title": default["title"],
            "subtitle": default["subtitle"],
            "params": dict(default["params"]),
            "custom_html": "",
            "prompt": None,
            "study": None,
            "user_events": [],
            "updated_at": time.time(),
        }
        data_root = _stage_data_root()
        self.blackboard = StudyBlackboard(
            storage_dir=data_root / ".eris_home" / "study_sessions",
            notebooks_dir=data_root / "data" / "study_notebooks",
            on_change=self._on_study_change,
        )
        self.conductor = StudyConductor(self.blackboard)
        self.worker = StudyWorkerPipeline(self.blackboard)
        self.synthesizer = MultiSourceSynthesizer(self.blackboard)
        self.bg_manager = StudyBackgroundManager(
            self.blackboard,
            on_milestone=self._on_worker_milestone,
        )

    def _on_worker_milestone(self, kind: str, summary: str, detail: dict[str, Any]) -> None:
        # Silent kitchen principle: Worker finishes quietly in RAM & refreshes Focus Desk PDF/chapters
        # WITHOUT interrupting Eris's speech or prematurely forcing a wall of text.
        with self._lock:
            self._state["study"] = self.blackboard.snapshot()
            self._broadcast_locked()

    def ensure_window_open(self, *, focus: bool = False) -> bool:
        if not self.auto_launch:
            return False
        now = time.monotonic()
        with self._lock:
            has_clients = bool(self._clients)
            if has_clients:
                if focus:
                    bring_stage_window_to_front()
                return False
            if now - self._last_launch_ts < 4.0:
                return False
            self._last_launch_ts = now
        return launch_app_window(self.url)

    def _on_study_change(self, study_snap: dict[str, Any]) -> None:
        with self._lock:
            self._state["study"] = study_snap
            self._broadcast_locked()

    def ensure_study_sample_loaded(self) -> None:
        snap = self.blackboard.snapshot()
        if snap.get("document"):
            return
        if SAMPLE_STUDY_DOC.is_file():
            doc = ingest_document(SAMPLE_STUDY_DOC, title="Pháp luật đại cương (Mẫu thực chiến)")
            self.blackboard.load_document(doc, goal_mode="exam_cram")
            self.worker.compile_document_sync(use_llm=False)
            self.blackboard.set_drill(
                question=(
                    "Ráp tay nhanh Câu 3 (4đ): Nam (21 tuổi, nhận thức bình thường) say rượu lái xe máy tông anh Hùng gãy chân (18%). "
                    "Gõ ngắn 5 mục ăn điểm!"
                ),
                rubric=[
                    "Khách thể: sức khỏe, tài sản và trật tự ATGT",
                    "Chủ thể: Nam 21 tuổi có năng lực trách nhiệm pháp lý",
                    "Mặt khách quan: hành vi, hậu quả, nhân quả",
                    "Mặt chủ quan: lỗi cố ý gián tiếp",
                    "Trách nhiệm pháp lý: trách nhiệm hình sự và trách nhiệm dân sự",
                ],
                hint="Đừng quên câu năng lực ở Chủ thể và mục 5 Trách nhiệm pháp lý!",
            )

    def switch_tab(self, tab: str, *, focus: bool) -> None:
        self.blackboard.set_active_tab(tab)
        if tab == "lab":
            with self._lock:
                scene = self._state["scene"]
            if scene not in LAB_ACTIONS:
                self.show_scene(scene="orbit")
            else:
                self.ensure_window_open(focus=focus)
            return
        self.open_study_board(focus=focus)

    def open_study_board(self, *, title: str | None = None, subtitle: str | None = None, focus: bool = True) -> dict[str, Any]:
        study_snap = self.blackboard.snapshot()
        with self._lock:
            self._state["visible"] = True
            self._state["scene"] = "study_board"
            self._state.pop("scene_requested", None)
            self._state.pop("lab", None)
            self._state["title"] = title or "Eris Focus Desk"
            self._state["subtitle"] = subtitle or ""
            self._state["study"] = study_snap
            self._broadcast_locked()
            snap = json.loads(json.dumps(self._state, ensure_ascii=False))
        snap["window_launched"] = self.ensure_window_open(focus=focus)
        return snap

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=32)
        with self._lock:
            self._clients.append(q)
            payload = json.dumps(self._state, ensure_ascii=False)
        q.put_nowait(payload)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            try:
                self._clients.remove(q)
            except ValueError:
                pass

    def _broadcast_locked(self) -> None:
        self._revision += 1
        self._state["revision"] = self._revision
        self._state["updated_at"] = time.time()
        payload = json.dumps(self._state, ensure_ascii=False)
        dead: list[queue.Queue[str]] = []
        for client_q in self._clients:
            try:
                if client_q.full():
                    try:
                        client_q.get_nowait()
                    except queue.Empty:
                        pass
                client_q.put_nowait(payload)
            except Exception:
                dead.append(client_q)
        for d in dead:
            try:
                self._clients.remove(d)
            except ValueError:
                pass

    def show_scene(
        self,
        *,
        scene: str,
        title: str | None = None,
        subtitle: str | None = None,
        params: dict[str, Any] | None = None,
        custom_html: str | None = None,
        question: str | None = None,
        choices: list[str] | None = None,
        hint: str | None = None,
    ) -> dict[str, Any]:
        scene_key = str(scene or "pendulum").strip().lower()
        if scene_key not in {*SCENE_DEFAULTS.keys(), "custom_html"}:
            scene_key = "pendulum"
        base = SCENE_DEFAULTS.get(scene_key, {"title": "Eris Stage", "subtitle": "", "params": {}})
        merged_params = dict(base.get("params") or {})
        if isinstance(params, dict):
            merged_params.update(params)

        with self._lock:
            self._state["visible"] = True
            previous = self._state["scene"]
            self._state["scene"] = scene_key
            self._state["scene_requested"] = True
            if scene_key in LAB_ACTIONS:
                self._state["lab"] = {"run": secrets.token_hex(8), "ack": 0, "pending": []}
            else:
                self._state.pop("lab", None)
            self._state["title"] = str(title or base.get("title") or "Eris Interactive Stage")
            self._state["subtitle"] = str(subtitle if subtitle is not None else base.get("subtitle") or "")
            self._state["params"] = merged_params
            self._state["custom_html"] = str(custom_html or "")[:120_000] if scene_key == "custom_html" else ""
            if question:
                self._state["prompt"] = {
                    "question": str(question),
                    "choices": [str(c) for c in (choices or [])[:6]],
                    "hint": str(hint or ""),
                    "target_param": "",
                    "selected_choice": None,
                    "asked_at": time.time(),
                }
            elif scene_key != previous or scene_key in LAB_ACTIONS:
                self._state["prompt"] = None
            self._broadcast_locked()
            snap = json.loads(json.dumps(self._state, ensure_ascii=False))

        opened = self.ensure_window_open()
        snap["window_launched"] = opened
        return snap

    def update_scene(
        self,
        *,
        params: dict[str, Any],
        title: str | None = None,
        subtitle: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._state["visible"] = True
            if isinstance(params, dict):
                current_params = dict(self._state.get("params") or {})
                current_params.update(params)
                self._state["params"] = current_params
            if title:
                self._state["title"] = str(title)
            if subtitle is not None:
                self._state["subtitle"] = str(subtitle)
            self._broadcast_locked()
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def ask_question(
        self,
        *,
        question: str,
        choices: list[str] | None = None,
        hint: str | None = None,
        target_param: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._state["visible"] = True
            self._state["prompt"] = {
                "question": str(question),
                "choices": [str(c) for c in (choices or [])[:6]],
                "hint": str(hint or ""),
                "target_param": str(target_param or ""),
                "selected_choice": None,
                "asked_at": time.time(),
            }
            self._broadcast_locked()
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def hide(self) -> dict[str, Any]:
        with self._lock:
            self._state["visible"] = False
            self._broadcast_locked()
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def lab_action(self, action: str, run: str = "", *, target: str = "", x: Any = None, y: Any = None) -> dict[str, Any]:
        with self._lock:
            lab = self._state.get("lab")
            scene = self._state["scene"]
            if not lab or not self._state["visible"] or (run and lab["run"] != run):
                return {"ok": False, "error": "inactive_lab"}
            cmd = _lab_command(scene, action, target, x, y)
            if not cmd:
                return {"ok": False, "error": "invalid_action"}
            pending = lab["pending"]
            if len(pending) >= (13 if action == "cancel" else 12):
                return {"ok": False, "error": "lab_busy"}
            if time.monotonic() - lab.get("received", 0) < 2:
                data = lab.get("sample") or {}
                if action in ("drop", "heavy_drop") and data.get("cargo", 0) >= 12:
                    return {"ok": False, "error": "cargo_limit"}
                if action == "cut" and data.get("mode") == "versus":
                    return {"ok": False, "error": "overload_only"}
                held = (lab.get("view") or {}).get("user", {}).get("holding")
                if held and target == held and action in ("grab", "place", "move"):
                    return {"ok": False, "error": "user_holding", "target": target}
            seq = lab["ack"] + len(pending) + 1
            pending.append({"id": seq, **cmd})
            _trace(lab, scene, "command", command=pending[-1], before=lab.get("sample"))
            self._broadcast_locked()
            return {"ok": True, "queued": seq, "run": lab["run"]}

    def lab_state(self) -> dict[str, Any]:
        with self._lock:
            lab = self._state.get("lab")
            if not lab or not self._state["visible"]:
                return {}
            age = time.monotonic() - lab.get("received", 0)
            return {
                "scene": self._state["scene"], "run": lab["run"], "ack": lab["ack"],
                "pending": [item["action"] for item in lab["pending"]],
                "sample": lab.get("sample") if age < 4 else None,
                "last_event": lab.get("last_event"),
                "view": lab.get("view") if age < 4 else None,
                "receipt": lab.get("receipt"),
                "world": WORLDS[self._state["scene"]].card(lab.get("sample") if age < 4 else None),
                "reflex": lab.get("reflex"),
                "age_ms": round(age * 1000) if "received" in lab else None,
            }

    def lab_report(self, payload: dict[str, Any]) -> bool:
        # Samples never broadcast back to SSE. Only deliberate user actions wake Eris.
        with self._lock:
            lab = self._state.get("lab")
            scene = self._state["scene"]
            if not lab or lab["run"] != payload.get("run") or not self._state["visible"]:
                return False
            ack = payload.get("ack")
            if type(ack) is not int or not lab["ack"] <= ack <= lab["ack"] + len(lab["pending"]):
                return False
            sample = payload.get("sample")
            if not isinstance(sample, dict):
                return False
            data = measurement(scene, sample)
            if data is None:
                return False
            event = payload.get("event")
            if event is not None and event not in LAB_ACTIONS[scene] + LAB_COMMON + ("drag", "holding", "takeover"):
                return False
            view = _lab_view(scene, payload["view"]) if "view" in payload else None
            if "view" in payload and view is None:
                return False
            target = payload.get("target")
            if target is not None and target not in LAB_TARGETS[scene]:
                return False
            status = payload.get("result")
            if status is not None and status not in LAB_RESULTS:
                return False
            now = time.monotonic()
            prior = lab.get("sample") or {}
            new_ack = ack > lab["ack"]
            if new_ack:
                cmd = lab["pending"][ack - lab["ack"] - 1]
                lab["receipt"] = {**cmd, "status": status or "done"}
                del lab["pending"][:ack - lab["ack"]]
                _trace(lab, scene, "receipt", receipt=lab["receipt"], sample=data)
            elif lab.get("receipt"):
                previous = ((lab.get("view") or {}).get("eris") or {}).get("holding")
                if previous and event == "takeover" and previous == target:
                    lab["receipt"] = {**lab["receipt"], "status": "taken"}
                elif previous and status == "timeout":
                    lab["receipt"] = {**lab["receipt"], "status": "timeout"}
            lab.update(ack=ack, received=now, sample=data, view=view)
            if event in ("reset", "repair", "undo") or new_ack and cmd["action"] in ("reset", "repair", "undo"):
                lab.pop("reflex", None)
            if payload.get("local") is True and status and target and not new_ack:
                lab["reflex"] = {"target": target, "status": status, "action": "place"}
                _trace(lab, scene, "reflex", receipt=lab["reflex"], sample=data)
            if event:
                detail = {"action": event, "sample": data}
                if target:
                    detail.update(target=target, xy=(view or {}).get("objects", {}).get(target))
                lab["last_event"] = detail
                events = self._state["user_events"]
                events.append({"kind": "lab", "scene": scene, "data": detail, "ts": time.time()})
                del events[:-25]
                _trace(lab, scene, "user", before=prior, **detail)
                if not view and event not in ("pause", "resume"):
                    emit_stage_wakeup("lab", f"Người dùng thao tác {event} {target or ''} trong {scene}.")
                    return True

            # The browser already sends heartbeats. No polling thread and no wakeups for cursor motion.
            changed = bool(prior) and any(data.get(k) != prior.get(k) for k in ("broken", "fallen", "result"))
            if changed:
                _trace(lab, scene, "physics", sample=data)
            if event or changed:
                if event and event not in ("pause", "resume", "holding", "takeover"):
                    lab["batch"] = (lab.get("batch", []) + [event])[-12:]
                if changed and data.get("cause") == "overload" and not lab.get("batch") and not new_ack and not prior.get("broken"):
                    lab["batch"] = ["overload"]
                lab["quiet_at"] = now + 0.85
                if now >= lab.get("glance_at", 0) or changed:
                    lab["glance_at"] = now + .25
                    emit_stage_wakeup("lab", "", packet_type="lab_activity", detail={
                        "run": lab["run"], "broken": bool(data.get("broken")), "scene": scene,
                    })
            if not lab.get("batch") or now < lab["quiet_at"] or lab["pending"]:
                return True
            if view and any(view[actor].get("holding") for actor in ("user", "eris")):
                return True
            if not data.get("settled", True) or (not data["paused"] and
                                      (scene == "collision" and not data["collided"])):
                return True
            batch = lab.pop("batch")
            if lab.get("last_event"):
                lab["last_event"]["after"] = data
            _trace(lab, scene, "outcome", actions=batch, sample=data)
            summary = f"{scene} · {', '.join(batch)}. Đọc sample hiện tại để phản ứng."
            emit_stage_wakeup("lab", summary, detail={"run": lab["run"]})
        return True

    def record_interaction(self, payload: dict[str, Any]) -> dict[str, Any]:
        kind = str(payload.get("kind") or "param_change").strip()
        with self._lock:
            if isinstance(payload.get("params"), dict):
                merged = dict(self._state.get("params") or {})
                merged.update(payload["params"])
                self._state["params"] = merged
            if kind == "answer" and isinstance(self._state.get("prompt"), dict):
                self._state["prompt"]["selected_choice"] = str(payload.get("choice") or "")
            event = {
                "kind": kind,
                "data": payload,
                "ts": round(time.time(), 3),
            }
            events = list(self._state.get("user_events") or [])
            events.append(event)
            self._state["user_events"] = events[-25:]
            self._broadcast_locked()
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def read_state(self, *, clear_events: bool = False) -> dict[str, Any]:
        with self._lock:
            snap = json.loads(json.dumps(self._state, ensure_ascii=False))
            if clear_events:
                self._state["user_events"] = []
            return snap


def read_windows_clipboard() -> str:
    """Fast, zero-window Windows clipboard reader using Win32 CF_UNICODETEXT (fallback to PowerShell)."""
    if os.name == "nt":
        CF_UNICODETEXT = 13
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        user32.GetClipboardData.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        try:
            if user32.OpenClipboard(None):
                try:
                    handle = user32.GetClipboardData(CF_UNICODETEXT)
                    if handle:
                        ptr = kernel32.GlobalLock(handle)
                        if ptr:
                            try:
                                return str(ctypes.wstring_at(ptr) or "").strip()
                            finally:
                                kernel32.GlobalUnlock(handle)
                finally:
                    user32.CloseClipboard()
        except Exception:
            pass
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            timeout=2.5,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return out.strip()
    except Exception:
        return ""


def bring_stage_window_to_front() -> bool:
    """Bring the existing Eris Focus Desk window to front on Windows so user stays focused."""
    if os.name != "nt" or os.getenv("ERIS_STAGE_NO_AUTOLAUNCH", "").strip() in {"1", "true", "yes"}:
        return False
    try:
        user32 = ctypes.windll.user32
        found_hwnd = ctypes.c_void_p(0)

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _enum_cb(hwnd: Any, _lparam: Any) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if "Eris · Focus Desk" in buf.value or "Eris · Interactive Stage" in buf.value:
                found_hwnd.value = hwnd
                return False
            return True

        user32.EnumWindows(_enum_cb, 0)
        if found_hwnd.value:
            SW_RESTORE = 9
            if user32.IsIconic(found_hwnd.value):
                user32.ShowWindow(found_hwnd.value, SW_RESTORE)
            user32.SetForegroundWindow(found_hwnd.value)
            return True
    except Exception:
        pass
    return False


def launch_app_window(url: str) -> bool:
    """Open a clean borderless app-mode window auto-docked on the left/center so Live2D stays clear on the right."""
    candidates: list[str] = []
    if os.name == "nt":
        program_files = [
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        rel_paths = [
            r"Microsoft\Edge\Application\msedge.exe",
            r"Google\Chrome\Application\chrome.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
        ]
        for base in program_files:
            if not base:
                continue
            for rel in rel_paths:
                full = Path(base) / rel
                if full.is_file():
                    candidates.append(str(full))
    for exe in ("msedge", "chrome", "google-chrome", "chromium"):
        found = shutil.which(exe)
        if found:
            candidates.append(found)

    for browser_exe in candidates:
        try:
            subprocess.Popen(
                [browser_exe, f"--app={url}", "--window-size=1080,820", "--window-position=48,54"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            continue
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


def _make_handler(hub: StageHub) -> type[BaseHTTPRequestHandler]:
    assets = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/index.html": ("index.html", "text/html; charset=utf-8"),
        "/stage.css": ("stage.css", "text/css; charset=utf-8"),
        "/stage.js": ("stage.js", "text/javascript; charset=utf-8"),
        "/lab.js": ("lab.js", "text/javascript; charset=utf-8"),
        "/hands.js": ("hands.js", "text/javascript; charset=utf-8"),
        "/scenery.js": ("scenery.js", "text/javascript; charset=utf-8"),
        "/wrecking.js": ("wrecking.js", "text/javascript; charset=utf-8"),
        "/bridge.js": ("bridge.js", "text/javascript; charset=utf-8"),
        "/studio.css": ("studio.css", "text/css; charset=utf-8"),
        "/vendor/matter.min.js": ("vendor/matter.min.js", "text/javascript; charset=utf-8"),
        "/vendor/matter-attractors.min.js": ("vendor/matter-attractors.min.js", "text/javascript; charset=utf-8"),
        "/desk.js": ("desk.js", "text/javascript; charset=utf-8"),
        "/vendor/pdf.min.mjs": ("vendor/pdf.min.mjs", "text/javascript; charset=utf-8"),
        "/vendor/pdf.worker.min.mjs": ("vendor/pdf.worker.min.mjs", "text/javascript; charset=utf-8"),
    }

    class StageRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Never print HTTP access logs to stdout (stdout is reserved for MCP JSON-RPC).
            return

        def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, data: Any) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, "application/json; charset=utf-8", body)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/health":
                self._send_json(HTTPStatus.OK, {"ok": True, "url": hub.url, "clients": hub.subscriber_count()})
                return
            if path == "/api/state":
                self._send_json(HTTPStatus.OK, hub.snapshot())
                return
            if path == "/api/pdf/file":
                snap = hub.blackboard.snapshot()
                pdf_path_str = str((snap.get("pdf_view") or {}).get("path") or "")
                pdf_file = Path(pdf_path_str) if pdf_path_str else None
                if not pdf_file or not pdf_file.is_file():
                    self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"No PDF loaded")
                    return
                total_size = pdf_file.stat().st_size
                range_hdr = self.headers.get("Range")
                if range_hdr and range_hdr.startswith("bytes="):
                    try:
                        spec = range_hdr[6:].split(",")[0].strip()
                        s_str, e_str = spec.split("-", 1)
                        start = int(s_str) if s_str else 0
                        end = int(e_str) if e_str else total_size - 1
                        start = max(0, min(start, total_size - 1))
                        end = max(start, min(end, total_size - 1))
                        chunk_len = end - start + 1
                        with pdf_file.open("rb") as fp:
                            fp.seek(start)
                            chunk = fp.read(chunk_len)
                        self.send_response(HTTPStatus.PARTIAL_CONTENT)
                        self.send_header("Content-Type", "application/pdf")
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
                        self.send_header("Content-Length", str(len(chunk)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(chunk)
                        return
                    except Exception:
                        pass
                data_bytes = pdf_file.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(data_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data_bytes)
                return
            if path == "/api/study/notebook":
                snap = hub.blackboard.snapshot()
                nb_path = str(snap.get("notebook_path") or "")
                md_text = hub.blackboard.export_markdown()
                if not snap.get("document") and not (snap.get("pdf_view") or {}).get("path") and not (snap.get("knowledge_map") or {}).get("core_10"):
                    nb_dir = hub.blackboard.notebooks_dir
                    if nb_dir is not None and nb_dir.is_dir():
                        latest_md = sorted(nb_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
                        if latest_md:
                            nb_path = str(latest_md[0])
                            md_text = latest_md[0].read_text(encoding="utf-8", errors="replace")
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "path": nb_path,
                        "markdown": md_text,
                        "revision": snap.get("revision", 0),
                    },
                )
                return
            if path == "/api/study/export":
                md = hub.blackboard.export_markdown().encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="eris_live_notes.md"')
                self.send_header("Content-Length", str(len(md)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(md)
                return
            if path == "/api/events":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                q = hub.subscribe()
                try:
                    while True:
                        try:
                            data = q.get(timeout=15.0)
                            frame = f"event: state\ndata: {data}\n\n".encode("utf-8")
                            self.wfile.write(frame)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    hub.unsubscribe(q)
                return
            if path in assets:
                filename, mime = assets[path]
                file_path = UI_DIR / filename
                if file_path.is_file():
                    self._send_bytes(HTTPStatus.OK, mime, file_path.read_bytes())
                    return
            self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not Found")

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length < 0 or length > 200_000:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False})
                return
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("Expected JSON object")
            except Exception:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_json"})
                return

            if path == "/api/lab":
                ok = isinstance(payload, dict) and hub.lab_report(payload)
                self._send_json(HTTPStatus.OK if ok else HTTPStatus.CONFLICT, {"ok": ok})
                return
            if path == "/api/interact":
                snap = hub.record_interaction(payload)
                if str(payload.get("kind") or "") == "answer":
                    choice = str(payload.get("choice") or "").strip()
                    if choice:
                        emit_stage_wakeup(
                            "socratic_answer",
                            f"Người dùng vừa chọn đáp án trên Stage: '{choice}'",
                            detail={"scene": snap.get("scene"), "choice": choice},
                        )
                self._send_json(HTTPStatus.OK, {"ok": True, "revision": snap["revision"]})
                return
            if path == "/api/demo":
                scene = str(payload.get("scene") or "pendulum")
                if scene == "study_board":
                    hub.ensure_study_sample_loaded()
                    snap = hub.open_study_board()
                    self._send_json(HTTPStatus.OK, {"ok": True, "state": snap})
                    return
                snap = hub.show_scene(
                    scene=scene,
                    title=payload.get("title"),
                    subtitle=payload.get("subtitle"),
                    params=payload.get("params") if isinstance(payload.get("params"), dict) else None,
                    custom_html=payload.get("custom_html"),
                    question=payload.get("question"),
                    choices=payload.get("choices") if isinstance(payload.get("choices"), list) else None,
                    hint=payload.get("hint"),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "state": snap})
                return
            if path == "/api/study/focus":
                aid = str(payload.get("anchor_id") or "")
                st = str(payload.get("status") or "viewing")
                hub.blackboard.record_user_focus(
                    anchor_id=aid,
                    status=st,
                    note=str(payload.get("note") or ""),
                )
                brief = hub.conductor.build_voice_brief()
                if st in {"confused", "read"}:
                    anchor_txt = str((brief.get("active_anchor") or {}).get("text") or "")[:160]
                    ev_name = "user_confused" if st == "confused" else "read_confirmed"
                    emit_stage_wakeup(
                        ev_name,
                        f"Dòng {aid}: {anchor_txt}",
                        detail={"anchor_id": aid, "status": st, "directive": brief.get("directive", "")},
                    )
                self._send_json(HTTPStatus.OK, {"ok": True, "brief": brief})
                return
            if path == "/api/study/goal":
                hub.blackboard.set_goal_mode(str(payload.get("goal_mode") or "exam_cram"))
                hub.worker.compile_document_async(use_llm=True)
                self._send_json(HTTPStatus.OK, {"ok": True})
                return
            if path == "/api/study/next":
                snap = hub.blackboard.snapshot()
                doc = snap.get("document") or {}
                anchors = doc.get("anchors") or []
                active = snap.get("active_anchor_id") or ""
                next_id = ""
                for idx, a in enumerate(anchors):
                    if a.get("anchor_id") == active and idx + 1 < len(anchors):
                        next_id = anchors[idx + 1]["anchor_id"]
                        break
                if not next_id and anchors:
                    next_id = anchors[0]["anchor_id"]
                if next_id:
                    hub.blackboard.set_spotlight(
                        next_id,
                        step="spotlight_read",
                        note="Đọc lướt dòng đang sáng rồi bấm 'Đã đọc' để Eris giảng tiếp.",
                    )
                self._send_json(HTTPStatus.OK, {"ok": True, "active_anchor_id": next_id})
                return
            if path == "/api/study/drill_answer":
                ans = str(payload.get("answer") or "")
                use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}

                def _grade_and_wake() -> None:
                    res = hub.worker.evaluate_drill_sync(ans, use_llm=use_llm)
                    emit_stage_wakeup(
                        "drill_graded",
                        f"Worker vừa chấm bài ráp tay: {res.get('score')}/{res.get('max_score')} điểm. {res.get('feedback', '')}",
                        detail=res,
                    )

                threading.Thread(target=_grade_and_wake, daemon=True).start()
                self._send_json(HTTPStatus.ACCEPTED, {"ok": True, "status": "grading"})
                return
            if path == "/api/desk/viewing":
                accepted = hub.blackboard.update_user_viewing(
                    tab=payload.get("tab"),
                    render_id=payload.get("render_id"),
                    rendered=payload.get("rendered"),
                    highlighted=payload.get("highlighted") is True,
                    page=payload.get("page"),
                    selected_text=payload.get("selected_text"),
                    visible_excerpt=payload.get("visible_excerpt"),
                )
                self._send_json(HTTPStatus.OK, {"ok": bool(accepted)})
                return
            if path == "/api/desk/tab":
                tab = str(payload.get("tab") or "pdf")
                hub.switch_tab(tab, focus=False)
                self._send_json(HTTPStatus.OK, {"ok": True, "tab": tab})
                return
            if path == "/api/desk/ask":
                question = str(payload.get("question") or "").strip()
                selected = str(payload.get("selected_text") or "").strip()
                page_no = payload.get("page")
                if selected:
                    hub.blackboard.update_user_viewing(page=page_no, selected_text=selected)
                if not question and selected:
                    question = f"Giải thích giúp tôi đoạn tôi vừa bôi ở trang {page_no or '?'}: \"{selected[:320]}\""
                elif selected and question:
                    question = f"[Đang xem trang {page_no or '?'}, bôi đoạn: \"{selected[:240]}\"] {question}"
                if not question:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False})
                    return
                # Forward directly as a clean user chat message to eris_core UDP 4243!
                try:
                    pkt = json.dumps({"type": "user_chat", "message": question}, ensure_ascii=False).encode("utf-8")
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                        sock.sendto(pkt, (ERIS_BACKEND_HOST, ERIS_BACKEND_PORT))
                    self._send_json(HTTPStatus.ACCEPTED, {"ok": True})
                except OSError:
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False})
                return
            if path == "/api/desk/save_note":
                title = str(payload.get("title") or "").strip()
                content = str(payload.get("content") or "").strip()
                page_no = payload.get("page")
                tag = str(payload.get("tag") or "summary")
                if not content:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False})
                    return
                if not title:
                    title = f"Ghi chú Trang {page_no}" if page_no else "Ghi chú từ sách"
                hub.blackboard.patch_live_note(
                    title=title,
                    content=content,
                    tag=tag,
                    anchor_id=f"Tr.{page_no}" if page_no else "",
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "notebook_path": hub.blackboard.snapshot().get("notebook_path", "")})
                return
            if path == "/api/desk/open_pdf":
                p_str = str(payload.get("path") or "").strip()
                pg = int(payload.get("page") or 1)
                if p_str and Path(p_str).is_file():
                    hub.blackboard.set_pdf_view(path=p_str, page=pg, activate_tab=True)
                    use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
                    hub.bg_manager.dispatch_triage(p_str, use_llm=use_llm)
                    hub.open_study_board(focus=True)
                    self._send_json(HTTPStatus.OK, {"ok": True})
                else:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "file_not_found"})
                return
            if path == "/api/study/synthesize":
                topic = str(payload.get("topic") or "Tổng hợp đa nguồn").strip()
                goal_mode = str(payload.get("goal_mode") or "deep_mastery")
                raw_sources: list[Any] = []
                if isinstance(payload.get("sources"), list):
                    raw_sources.extend(payload["sources"])
                if isinstance(payload.get("sources_text"), str):
                    raw_sources.extend(split_raw_sources(payload["sources_text"]))
                if isinstance(payload.get("files"), list):
                    for f in payload["files"]:
                        if isinstance(f, dict) and f.get("content"):
                            raw_sources.append({"name": str(f.get("name") or "file"), "content": str(f.get("content"))})
                if not raw_sources:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "no_sources"})
                    return
                use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
                hub.open_study_board(title=f"Đang tổng hợp · {topic}")

                def _run_synth() -> None:
                    hub.synthesizer.synthesize_into_blackboard(
                        topic=topic,
                        raw_sources=raw_sources,
                        goal_mode=goal_mode,
                        use_llm=use_llm,
                    )
                    hub.open_study_board(title=f"Tổng hợp · {topic}")

                threading.Thread(target=_run_synth, daemon=True).start()
                self._send_json(HTTPStatus.ACCEPTED, {"ok": True, "status": "synthesizing", "source_count": len(raw_sources)})
                return
            if path == "/api/hide":
                snap = hub.hide()
                self._send_json(HTTPStatus.OK, {"ok": True, "revision": snap["revision"]})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False})

    return StageRequestHandler


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_http_server(hub: StageHub) -> ThreadingHTTPServer:
    server = _ReusableThreadingHTTPServer((hub.host, hub.port), _make_handler(hub))
    hub.port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True)
    thread.start()
    return server


def dispatch_tool_call(hub: StageHub, name: str, arguments: dict[str, Any]) -> str:
    args = arguments if isinstance(arguments, dict) else {}
    if name == "lab_state":
        return json.dumps(hub.lab_state())
    if name == "lab_action":
        return json.dumps(hub.lab_action(
            str(args.get("action") or ""), str(args.get("run") or ""),
            target=str(args.get("target") or ""), x=args.get("x"), y=args.get("y"),
        ))
    if name == "stage_show":
        snap = hub.show_scene(
            scene=str(args.get("scene") or "pendulum"),
            title=args.get("title"),
            subtitle=args.get("subtitle"),
            params=args.get("params") if isinstance(args.get("params"), dict) else None,
            custom_html=args.get("custom_html"),
            question=args.get("question"),
            choices=args.get("choices") if isinstance(args.get("choices"), list) else None,
            hint=args.get("hint"),
        )
        return json.dumps(
            {
                "ok": True,
                "url": hub.url,
                "scene": snap["scene"],
                "run": (snap.get("lab") or {}).get("run"),
                "title": snap["title"],
                "params": snap["params"],
                "window_launched": snap.get("window_launched", False),
                "connected_clients": hub.subscriber_count(),
            },
            ensure_ascii=False,
        )
    if name == "stage_update":
        snap = hub.update_scene(
            params=args.get("params") if isinstance(args.get("params"), dict) else {},
            title=args.get("title"),
            subtitle=args.get("subtitle"),
        )
        return json.dumps({"ok": True, "scene": snap["scene"], "params": snap["params"]}, ensure_ascii=False)
    if name == "stage_ask":
        snap = hub.ask_question(
            question=str(args.get("question") or ""),
            choices=args.get("choices") if isinstance(args.get("choices"), list) else None,
            hint=args.get("hint"),
            target_param=args.get("target_param"),
        )
        return json.dumps({"ok": True, "prompt": snap["prompt"]}, ensure_ascii=False)
    if name == "stage_state":
        snap = hub.read_state(clear_events=bool(args.get("clear_events", False)))
        return json.dumps(
            {
                "visible": snap["visible"],
                "scene": snap["scene"],
                "params": snap["params"],
                "prompt": snap["prompt"],
                "user_events": snap["user_events"],
                "lab": hub.lab_state(),
                "connected_clients": hub.subscriber_count(),
            },
            ensure_ascii=False,
        )
    if name == "stage_hide":
        hub.hide()
        return json.dumps({"ok": True, "visible": False}, ensure_ascii=False)
    if name == "study_load_doc":
        raw_src = str(args.get("path_or_text") or "").strip()
        goal = str(args.get("goal_mode") or "exam_cram")
        start_pg = int(args["start_page"]) if args.get("start_page") else None
        end_pg = int(args["end_page"]) if args.get("end_page") else None
        doc = ingest_document(raw_src, title=args.get("title"), start_page=start_pg, end_page=end_pg)
        hub.blackboard.load_document(doc, goal_mode=goal)
        use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
        hub.worker.compile_document_async(use_llm=use_llm)
        snap = hub.open_study_board(title=f"Học cùng Eris · {doc.title}")
        return json.dumps(
            {
                "ok": True,
                "url": hub.url,
                "doc_title": doc.title,
                "anchor_count": len(doc.anchors),
                "goal_mode": goal,
                "window_launched": snap.get("window_launched", False),
                "brief": hub.conductor.build_voice_brief(),
            },
            ensure_ascii=False,
        )
    if name == "study_spotlight":
        ok, _ = hub.blackboard.set_spotlight(
            str(args.get("anchor_id") or ""),
            step=str(args.get("step") or "spotlight_read"),
            note=str(args.get("note") or ""),
        )
        hub.open_study_board()
        return json.dumps({"ok": ok, "brief": hub.conductor.build_voice_brief()}, ensure_ascii=False)
    if name == "study_drill":
        hub.blackboard.set_drill(
            question=str(args.get("question") or ""),
            rubric=args.get("rubric") if isinstance(args.get("rubric"), list) else None,
            hint=str(args.get("hint") or ""),
            anchor_id=args.get("anchor_id"),
        )
        hub.open_study_board()
        return json.dumps({"ok": True, "brief": hub.conductor.build_voice_brief()}, ensure_ascii=False)
    if name == "study_patch_note":
        hub.blackboard.patch_live_note(
            title=str(args.get("title") or "Ghi chú"),
            content=str(args.get("content") or ""),
            tag=str(args.get("tag") or "summary"),
            anchor_id=str(args.get("anchor_id") or ""),
        )
        return json.dumps({"ok": True, "live_notes_count": len(hub.blackboard.snapshot().get("live_notes") or [])}, ensure_ascii=False)
    if name == "study_turn":
        def navigate(options: dict) -> dict:
            return json.loads(dispatch_tool_call(hub, "desk_open_pdf", options))

        use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
        return json.dumps(run_lesson(hub, args, navigate, use_llm=use_llm), ensure_ascii=False)
    if name == "study_brief":
        return encode_voice_brief(hub.conductor.build_voice_brief())
    if name == "study_synthesize_sources":
        topic = str(args.get("topic") or "Tổng hợp đa nguồn")
        raw_sources = args.get("sources") if isinstance(args.get("sources"), list) else []
        goal_mode = str(args.get("goal_mode") or "deep_mastery")
        use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
        res = hub.synthesizer.synthesize_into_blackboard(
            topic=topic,
            raw_sources=raw_sources,
            goal_mode=goal_mode,
            use_llm=use_llm,
        )
        hub.open_study_board(title=f"Tổng hợp · {topic}")
        res["url"] = hub.url
        res["brief"] = hub.conductor.build_voice_brief()
        return json.dumps(res, ensure_ascii=False)
    if name == "study_from_clipboard":
        clip = read_windows_clipboard()
        if not clip:
            return json.dumps({"ok": False, "error": "clipboard_empty"}, ensure_ascii=False)
        sources = split_raw_sources(clip)
        topic = str(args.get("topic") or clip.splitlines()[0][:64] or "Tài liệu từ Clipboard").strip()
        goal_mode = str(args.get("goal_mode") or "deep_mastery")
        use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
        res = hub.synthesizer.synthesize_into_blackboard(
            topic=topic,
            raw_sources=sources,
            goal_mode=goal_mode,
            use_llm=use_llm,
        )
        hub.open_study_board(title=f"Clipboard · {topic}")
        res["url"] = hub.url
        res["brief"] = hub.conductor.build_voice_brief()
        return json.dumps(res, ensure_ascii=False)
    if name == "study_dispatch_triage":
        raw_src = str(args.get("path_or_text") or "").strip()
        use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
        if raw_src.lower().endswith(".pdf") and Path(raw_src).is_file():
            hub.blackboard.set_pdf_view(path=raw_src, page=int(args.get("page") or 1), activate_tab=True)
        res = hub.bg_manager.dispatch_triage(raw_src, title=args.get("title"), use_llm=use_llm)
        hub.open_study_board(title=args.get("title") or Path(raw_src).stem[:52], focus=True)
        res["url"] = hub.url
        res["brief"] = hub.conductor.build_voice_brief()
        return json.dumps(res, ensure_ascii=False)
    if name == "study_update_contract":
        hub.blackboard.update_learning_contract(
            purpose=args.get("purpose"),
            deadline=args.get("deadline"),
            prior_level=args.get("prior_level"),
            energy=args.get("energy"),
            focus_chapters=args.get("focus_chapters") if isinstance(args.get("focus_chapters"), list) else None,
        )
        return json.dumps({"ok": True, "brief": hub.conductor.build_voice_brief()}, ensure_ascii=False)
    if name == "study_progress_topic":
        use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
        res = hub.bg_manager.mark_topic_and_prefetch_next(
            str(args.get("topic_id") or ""),
            status=str(args.get("status") or "discussing"),
            user_own_words=args.get("user_own_words"),
            use_llm=use_llm,
        )
        res["brief"] = hub.conductor.build_voice_brief()
        return json.dumps(res, ensure_ascii=False)
    if name == "study_dispatch_scout":
        use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
        res = hub.bg_manager.dispatch_scout(
            scope=str(args.get("scope") or ""),
            start_page=int(args["start_page"]) if args.get("start_page") else None,
            end_page=int(args["end_page"]) if args.get("end_page") else None,
            angle=str(args.get("angle") or ""),
            use_llm=use_llm,
        )
        return json.dumps(res, ensure_ascii=False)
    if name == "study_consume_inbox":
        items = hub.blackboard.consume_ready_inbox()
        return json.dumps({"ok": True, "consumed": items}, ensure_ascii=False)
    if name in {"desk_open_pdf", "desk_highlight"}:
        p_str = str(args.get("path") or "").strip().strip('"').strip("'")
        snap = hub.blackboard.snapshot()
        cur_pdf = str((snap.get("pdf_view") or {}).get("path") or "")
        target_path = p_str or cur_pdf
        # Smart fallback: if partial filename was passed or cur_pdf is empty, search Downloads/Documents/workspace
        if name == "desk_open_pdf" and (not target_path or not Path(target_path).is_file()):
            search_roots = [
                Path.home() / "Downloads",
                Path.home() / "Documents",
                Path.home() / "Desktop",
                WORKSPACE_ROOT,
            ]
            needle = Path(p_str).stem.lower() if p_str else ""
            best_pdf: Path | None = None
            for root_dir in search_roots:
                if not root_dir.is_dir():
                    continue
                try:
                    pdfs = sorted(root_dir.glob("*.pdf"), key=lambda x: x.stat().st_mtime, reverse=True)
                except OSError:
                    continue
                if needle:
                    tokens = [t for t in re.split(r"[^a-z0-9à-ỹ]+", needle) if len(t) >= 2]
                    matched = next(
                        (f for f in pdfs if needle in f.name.lower() or (tokens and all(t in f.name.lower() for t in tokens))),
                        None,
                    )
                    if not matched and tokens:
                        scored = sorted(
                            ((sum(1 for t in tokens if t in f.name.lower()), f) for f in pdfs),
                            key=lambda x: x[0],
                            reverse=True,
                        )
                        if scored and scored[0][0] >= max(1, len(tokens) // 2):
                            matched = scored[0][1]
                    if matched:
                        best_pdf = matched
                        break
                elif pdfs and best_pdf is None:
                    best_pdf = pdfs[0]
            if best_pdf is not None:
                target_path = str(best_pdf.resolve())
        if not target_path or Path(target_path).suffix.lower() != ".pdf" or not Path(target_path).is_file():
            return json.dumps({"ok": False, "error": "pdf_not_found"})
        target_path = str(Path(target_path).resolve())
        total = pdf_page_count(target_path)
        requested = int(args["page"]) if args.get("page") is not None else (
            int(snap["pdf_view"]["page"]) if target_path == cur_pdf else 1
        )
        if not 1 <= requested <= total:
            return json.dumps({"ok": False, "error": "invalid_page", "total_pages": total})
        quote = str(args.get("highlight_quote") or args.get("quote") or "").strip()
        if (name == "desk_highlight" and not quote) or len(quote) > 400:
            return json.dumps({"ok": False, "error": "invalid_quote"})
        pg = requested
        if quote:
            match = find_quote_page_in_pdf(target_path, quote, hint_page=requested, radius=18)
            if match is None:
                return json.dumps({"ok": False, "error": "quote_not_found", "requested_page": requested,
                                   "highlighted": False})
            pg = match
        view = hub.blackboard.set_pdf_view(
            path=target_path, page=pg, total_pages=total, highlight_quote=quote,
            highlight_label=str(args.get("highlight_label") or args.get("label") or "") if pg == requested else "",
            activate_tab=True, expected_token=args.get("expected_token"),
        )
        if not view:
            return json.dumps({"ok": False, "error": "stale_page"})
        view = view["pdf_view"]
        if target_path != cur_pdf:
            use_llm = os.getenv("ERIS_STAGE_OFFLINE_WORKER", "").strip() not in {"1", "true", "yes"}
            hub.bg_manager.dispatch_triage(target_path, use_llm=use_llm, auto_prefetch_first=False)
        hub.open_study_board(title=Path(target_path).stem[:56], focus=True)
        # Direct calls may just enqueue navigation. Speech waits for a matching browser receipt.
        wait = args.get("wait_render") is True
        receipt = hub.blackboard.wait_for_render(view["render_id"], 2.0 if wait else 0)
        status = receipt.get("render_status", "pending")
        if receipt.get("render_id") != view["render_id"] or receipt.get("page") != pg:
            status = "superseded"
        highlighted = status == "rendered" and bool(receipt.get("highlighted"))
        error = ""
        if status in {"failed", "superseded"} or (wait and status == "pending"):
            error = "render_" + status
        elif status == "rendered" and quote and not highlighted:
            error = "highlight_failed"
        return json.dumps({
            "ok": not error, "error": error, "page": pg, "requested_page": requested,
            "render_status": status, "highlighted": highlighted, "tab": "pdf", "path": target_path, "url": hub.url,
        }, ensure_ascii=False)
    if name == "desk_show_concept":
        hub.blackboard.set_concept_card(
            title=str(args.get("title") or "Kiến thức nền"),
            markdown=str(args.get("markdown") or ""),
            kicker=str(args.get("kicker") or "KIẾN THỨC NỀN"),
            trap=str(args.get("trap") or ""),
            question=str(args.get("question") or ""),
            activate_tab=True,
        )
        hub.open_study_board(title=str(args.get("title") or "Kiến thức nền"), focus=True)
        return json.dumps({"ok": True, "tab": "concept", "url": hub.url}, ensure_ascii=False)
    if name == "desk_switch_tab":
        tab = str(args.get("tab") or "pdf")
        hub.switch_tab(tab, focus=True)
        return json.dumps({"ok": True, "tab": tab}, ensure_ascii=False)
    raise ValueError(f"Unknown stage tool: {name}")


def run_mcp_stdio_loop(hub: StageHub) -> None:
    """Minimal JSON-RPC 2.0 MCP Stdio server loop."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        rid = req.get("id")
        method = str(req.get("method") or "")
        params = req.get("params") if isinstance(req.get("params"), dict) else {}

        # Notifications have no id and expect no response.
        if rid is None:
            continue

        try:
            if method == "initialize":
                result: Any = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "eris-interactive-stage", "version": "1.0.0"},
                }
            elif method == "tools/list":
                result = {"tools": TOOLS_SPEC}
            elif method == "tools/call":
                tool_name = str(params.get("name") or "")
                tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
                text = dispatch_tool_call(hub, tool_name, tool_args)
                result = {"content": [{"type": "text", "text": text}]}
            else:
                raise ValueError(f"Unsupported method: {method}")
            resp = {"jsonrpc": "2.0", "id": rid, "result": result}
        except Exception as exc:
            resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": str(exc)}}

        sys.stdout.write(json.dumps(resp, ensure_ascii=True) + "\n")
        sys.stdout.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Eris Interactive Stage MCP Server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--standalone", action="store_true", help="Run HTTP/SSE UI only (no MCP stdio loop)")
    parser.add_argument("--study", action="store_true", help="Preload the Study Board sample on startup")
    parser.add_argument("--open", action="store_true", help="Immediately open app window in standalone mode")
    args = parser.parse_args()

    hub = StageHub(host=args.host, port=args.port, auto_launch=not args.standalone or args.open)
    if args.study:
        hub.ensure_study_sample_loaded()
        hub.open_study_board()
    httpd = start_http_server(hub)
    try:
        if args.standalone:
            print(f"[Eris Stage] Running at {hub.url}", flush=True)
            if args.open:
                launch_app_window(hub.url)
            while True:
                time.sleep(1.0)
        else:
            run_mcp_stdio_loop(hub)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()
