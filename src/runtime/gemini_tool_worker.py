# -*- coding: utf-8 -*-
"""Gemini Docker Tool & Vision Worker (127.0.0.1:8000/v1/chat/completions).

Offloads multi-step machine tool loops (files, search, MCP) and real screenshot
vision (base64 PNG) to the local Gemini Web Docker so DeepSeek (5103) stays
focused on Eris's INFJ voice/orchestration with tiny, safe payloads.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable

import requests


class GeminiToolWorker:
    def __init__(
        self,
        *,
        capability: Any,
        base_url: str | None = None,
        model: str | None = None,
        timeout_sec: int = 22,
        caller: Callable[[list[dict[str, Any]]], str] | None = None,
    ) -> None:
        self.capability = capability
        self.base_url = (
            base_url
            or os.getenv("ERIS_GEMINI_DOCKER_URL")
            or "http://127.0.0.1:8000/v1"
        ).strip().rstrip("/")
        self.model = (
            model
            or os.getenv("ERIS_GEMINI_TOOL_MODEL")
            or "gemini-4-hydrogen"
        ).strip()
        self.timeout_sec = max(5, int(timeout_sec))
        self._caller = caller
        self._unhealthy_until = 0.0

    def is_available(self, *, timeout: float = 2.0) -> bool:
        if self._caller is not None:
            return True
        if time.monotonic() < self._unhealthy_until:
            return False
        try:
            r = requests.get(f"{self.base_url}/models", timeout=timeout)
            if r.status_code < 400:
                return True
        except Exception:
            pass
        self._unhealthy_until = time.monotonic() + 12.0
        return False

    def translate_to_japanese(self, text: str, *, timeout: float = 8.0) -> str:
        """Fast fallback translation to natural Japanese when primary LLM omits speech_ja."""
        clean = (text or "").strip()
        if not clean or not self.is_available(timeout=1.5):
            return ""
        try:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "Translate the user's Vietnamese dialogue line into natural, concise spoken Japanese "
                        "(casual-intimate female tone, no roleplay *actions*, no quotes, output ONLY the Japanese text)."
                    ),
                },
                {"role": "user", "content": clean[:360]},
            ]
            if self._caller is not None:
                return self._caller(messages).strip()
            resp = requests.post(
                f"{self.base_url}/chat/completions",
                headers={"Content-Type": "application/json"},
                json={"model": self.model, "messages": messages, "stream": False},
                timeout=timeout,
            )
            resp.raise_for_status()
            out = str(resp.json()["choices"][0]["message"].get("content") or "").strip()
            return out.strip('"“”「」')
        except Exception:
            return ""

    def _call_gemini(self, messages: list[dict[str, Any]]) -> str:
        if self._caller is not None:
            return self._caller(messages)
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Content-Type": "application/json"},
            json={"model": self.model, "messages": messages, "stream": False},
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        return str(resp.json()["choices"][0]["message"].get("content") or "").strip()

    @staticmethod
    def _extract_json(raw: str) -> dict[str, Any] | None:
        text = raw.strip()
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
        cand = m.group(1) if m else (text if text.startswith("{") and text.endswith("}") else "")
        if not cand:
            return None
        try:
            obj = json.loads(cand)
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None

    @staticmethod
    def _extract_screenshot_path(output: str) -> Path | None:
        m = re.search(r"Screenshot saved:\s*(.+?\.png)", output or "")
        if not m:
            return None
        p = Path(m.group(1).strip())
        return p if p.is_file() else None

    def run_task(self, task: str, *, max_steps: int = 4) -> dict[str, Any]:
        if not self.is_available(timeout=2.0):
            return {
                "status": "unavailable",
                "facts": f"Gemini Docker ({self.base_url}) không phản hồi trong 2s — hãy dùng trực tiếp agent_tools (read_file/list_dir/search_files).",
                "tool_events": [],
            }
        tools = self.capability.registry.list_tools()
        tool_catalog = "\n".join(f"- {t.name}: {t.description}" for t in tools)
        system_prompt = (
            "Bạn là Gemini Tool & Vision Worker nội bộ chạy TRỰC TIẾP trên máy Windows local của người dùng.\n"
            "Nhiệm vụ: dùng các tool dưới đây để thu thập dữ kiện thật trên máy (ưu tiên list_dir, read_file, search_files cho đường dẫn C:\\...; "
            "tránh gọi run_shell trừ khi thật sự cần) rồi trả về bản tóm tắt NGẮN GỌN, CHÍNH XÁC.\n"
            f"Danh sách tool:\n{tool_catalog}\n\n"
            'Để gọi tool, chỉ trả về JSON: {"tool": "<tên_tool>", "args": {...}}\n'
            'Khi đã đủ dữ kiện để báo cáo lại cho Eris, chỉ trả về JSON: {"done": true, "facts": "<tóm tắt ngắn gọn>"}'
        )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Yêu cầu cần kiểm tra: {task}"},
        ]
        tool_events: list[dict[str, Any]] = []

        for _step in range(max(1, max_steps)):
            try:
                raw = self._call_gemini(messages)
            except Exception as exc:
                return {
                    "status": "unavailable",
                    "facts": f"Gemini Docker ({self.base_url}) chưa sẵn sàng: {exc}",
                    "tool_events": tool_events,
                }

            parsed = self._extract_json(raw)
            if parsed and parsed.get("done"):
                return {
                    "status": "ok",
                    "facts": str(parsed.get("facts") or "").strip(),
                    "tool_events": tool_events,
                }

            if parsed and isinstance(parsed.get("tool"), str):
                t_name = str(parsed["tool"]).strip()
                t_args = dict(parsed.get("args") or {})
                res = self.capability.invoke_for_root(
                    arguments={"tool": t_name, "args": t_args},
                    event=None,
                    recent_history=(),
                )
                tool_events.append(dict(res))
                messages.append({"role": "assistant", "content": raw})

                out_text = str(res.get("output") or "")[:4000]
                shot_path = self._extract_screenshot_path(out_text) if t_name == "capture_screen" else None
                if shot_path is not None:
                    b64 = base64.b64encode(shot_path.read_bytes()).decode("ascii")
                    messages.append(
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": f"[TOOL RESULT: {t_name}]\n{out_text}\nHãy mô tả ngắn gọn nội dung ảnh màn hình này."},
                                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                            ],
                        }
                    )
                else:
                    messages.append({"role": "user", "content": f"[TOOL RESULT: {t_name}]\n{out_text}"})
                continue

            # Plain-text factual summary fallback
            return {"status": "ok", "facts": raw.strip()[:2000], "tool_events": tool_events}

        return {
            "status": "ok",
            "facts": "Đã hoàn tất các bước kiểm tra công cụ.",
            "tool_events": tool_events,
        }
