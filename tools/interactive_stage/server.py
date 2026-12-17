# -*- coding: utf-8 -*-
"""Eris Interactive Stage — MCP Stdio Server + Localhost SSE Holographic Panel.

Provides MCP tools for Eris / Gemini Worker to launch and drive real-time interactive
math & physics simulations (pendulum, projectile, wave, function_plot, or custom_html)
while Eris explains and asks Socratic follow-up questions.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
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

from runtime.study_orchestrator import (  # noqa: E402
    MultiSourceSynthesizer,
    StudyBlackboard,
    StudyConductor,
    StudyWorkerPipeline,
    ingest_document,
    split_raw_sources,
)

SAMPLE_STUDY_DOC = WORKSPACE_ROOT / "data" / "study_samples" / "pldc_sample.md"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.getenv("ERIS_STAGE_PORT", "5188"))
ERIS_BACKEND_HOST = os.getenv("ERIS_BACKEND_HOST", "127.0.0.1")
ERIS_BACKEND_PORT = int(os.getenv("ERIS_BACKEND_PORT", "4243"))


def emit_stage_wakeup(event: str, summary: str, *, detail: dict[str, Any] | None = None) -> bool:
    """Send a tiny UDP event to eris_core (port 4243) so Eris speaks immediately on Stage actions."""
    if os.getenv("ERIS_STAGE_NO_WAKEUP", "").strip() in {"1", "true", "yes"}:
        return False
    payload = {
        "type": "stage_event",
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

SCENE_DEFAULTS: dict[str, dict[str, Any]] = {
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
                    "enum": ["pendulum", "projectile", "wave", "function_plot", "custom_html"],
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
        self.blackboard = StudyBlackboard(
            storage_dir=WORKSPACE_ROOT / ".eris_home" / "study_sessions",
            on_change=self._on_study_change,
        )
        self.conductor = StudyConductor(self.blackboard)
        self.worker = StudyWorkerPipeline(self.blackboard)
        self.synthesizer = MultiSourceSynthesizer(self.blackboard)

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

    def open_study_board(self, *, title: str | None = None, subtitle: str | None = None) -> dict[str, Any]:
        study_snap = self.blackboard.snapshot()
        with self._lock:
            self._state["visible"] = True
            self._state["scene"] = "study_board"
            self._state["title"] = title or "Eris Study Board · Học cùng Eris"
            self._state["subtitle"] = subtitle or "Document Spotlight • Sổ tay sống • Vấn đáp 2 chiều"
            self._state["study"] = study_snap
            self._broadcast_locked()
            snap = json.loads(json.dumps(self._state, ensure_ascii=False))
        snap["window_launched"] = self.ensure_window_open()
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

    def ensure_window_open(self) -> bool:
        if not self.auto_launch:
            return False
        now = time.monotonic()
        with self._lock:
            if self._clients:
                return False
            if now - self._last_launch_ts < 4.0:
                return False
            self._last_launch_ts = now
        return launch_app_window(self.url)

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
            self._state["scene"] = scene_key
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
            elif scene_key != self._state.get("scene"):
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


def launch_app_window(url: str) -> bool:
    """Open a clean borderless app-mode window on Windows (Edge/Chrome), fallback to default browser."""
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
                [browser_exe, f"--app={url}", "--window-size=960,680"],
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
        doc = ingest_document(raw_src, title=args.get("title"))
        hub.blackboard.load_document(doc, goal_mode=goal)
        hub.worker.compile_document_async(use_llm=True)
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
    if name == "study_brief":
        return json.dumps(hub.conductor.build_voice_brief(), ensure_ascii=False)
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

        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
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
