# -*- coding: utf-8 -*-
"""Gemini Docker Tool & Vision Worker (127.0.0.1:8000/v1/chat/completions).

Offloads multi-step machine tool loops (project_overview, batch read_file, search_files,
MCP) and real screenshot vision (base64 PNG) to local Gemini Web Docker so DeepSeek (5103)
stays focused on Eris's INFJ voice/orchestration with tiny, safe payloads.

Important protocol note (verified live against 127.0.0.1:8000):
- Gemini Web Docker hangs when given `role: "system"` messages, so `_call_gemini` always
  flattens multi-turn / system instructions into a single `role: "user"` message.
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
        timeout_sec: int = 25,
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

    @staticmethod
    def _flatten_to_single_user_message(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Gemini Web Docker hangs on `role: system`; merge cleanly into 1 `user` message."""
        if len(messages) == 1 and messages[0].get("role") == "user":
            return messages
        text_parts: list[str] = []
        image_blocks: list[dict[str, Any]] = []
        for msg in messages:
            role = str(msg.get("role") or "user").upper()
            content = msg.get("content")
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict):
                        if item.get("type") == "text":
                            text_parts.append(f"[{role}]\n{item.get('text', '')}")
                        elif item.get("type") == "image_url":
                            image_blocks.append(item)
            else:
                text_parts.append(f"[{role}]\n{str(content or '')}")
        merged_text = "\n\n".join(p for p in text_parts if p.strip())
        if image_blocks:
            return [{"role": "user", "content": [{"type": "text", "text": merged_text}, *image_blocks]}]
        return [{"role": "user", "content": merged_text}]

    def _call_gemini(self, messages: list[dict[str, Any]]) -> str:
        if self._caller is not None:
            return self._caller(messages)
        payload_msgs = self._flatten_to_single_user_message(messages)
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Content-Type": "application/json"},
            json={"model": self.model, "messages": payload_msgs, "stream": False},
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        return str(resp.json()["choices"][0]["message"].get("content") or "").strip()

    def translate_to_japanese(self, text: str, *, timeout: float = 10.0) -> str:
        """Fast fallback translation to natural Japanese when primary LLM omits speech_ja."""
        clean = (text or "").strip()
        if not clean or not self.is_available(timeout=1.5):
            return ""
        try:
            prompt = (
                "Translate the following Vietnamese dialogue line into natural, concise spoken Japanese "
                "(casual-intimate female tone, no roleplay *actions*, no quotes, output ONLY the Japanese text):\n"
                + clean[:360]
            )
            if self._caller is not None:
                return self._caller([{"role": "user", "content": prompt}]).strip()
            resp = requests.post(
                f"{self.base_url}/chat/completions",
                headers={"Content-Type": "application/json"},
                json={"model": self.model, "messages": [{"role": "user", "content": prompt}], "stream": False},
                timeout=timeout,
            )
            resp.raise_for_status()
            out = str(resp.json()["choices"][0]["message"].get("content") or "").strip()
            return out.strip('"“”「」')
        except Exception:
            return ""

    @staticmethod
    def _extract_json(raw: str) -> dict[str, Any] | None:
        text = raw.strip()
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
        cand = m.group(1) if m else ""
        if not cand:
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                cand = text[start : end + 1]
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

    def compose_progress_yap(
        self,
        *,
        user_text: str,
        progress_summary: str,
        snippet: str,
        already_said: str = "",
        timeout: float = 8.0,
    ) -> tuple[str, str]:
        """Generate a 1-sentence natural Eris mid-work remark via Gemini (0 calls to DeepSeek 5103)."""
        if not self.is_available(timeout=1.5):
            return ("", "")
        prompt = (
            "Bạn là Eris (cô bạn đồng hành thông minh, tự nhiên, hơi dí dỏm, xưng 'tôi' - 'bạn').\n"
            f"Người dùng vừa nhờ: {user_text[:220]}\n"
            f"Bạn vừa nói mở đầu: {already_said[:160] or '(chưa nói gì)'}\n"
            f"Tiến độ vừa tìm thấy: {progress_summary}\n"
            f"Trích đoạn mới đọc được:\n{snippet[:450]}\n\n"
            "Hãy viết ĐÚNG 1 câu ngắn tự nhiên (10-22 chữ tiếng Việt) để nói chêm trong lúc vẫn đang đọc tiếp "
            "(kiểu: 'À thấy rồi, nằm tận trang 173 lận — chờ tôi liếc nhanh câu đầu cái đã…'). "
            "KHÔNG lặp lại câu mở đầu, KHÔNG dùng dấu *hành động*, KHÔNG giảng dài vì lát nữa mới chốt.\n"
            'Trả về JSON duy nhất: {"say":"<1 câu tiếng Việt>","speech_ja":"<1 câu tiếng Nhật khớp ý>"}'
        )
        try:
            if self._caller is not None:
                raw = self._caller([{"role": "user", "content": prompt}])
            else:
                resp = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Content-Type": "application/json"},
                    json={"model": self.model, "messages": [{"role": "user", "content": prompt}], "stream": False},
                    timeout=timeout,
                )
                resp.raise_for_status()
                raw = str(resp.json()["choices"][0]["message"].get("content") or "").strip()
            parsed = self._extract_json(raw)
            if parsed and parsed.get("say"):
                return (str(parsed.get("say") or "").strip(), str(parsed.get("speech_ja") or "").strip())
        except Exception:
            pass
        return ("", "")

    @staticmethod
    def _summarize_batch_progress(batch: list[dict[str, Any]], result_blocks: list[str]) -> str:
        parts: list[str] = []
        merged = "\n".join(result_blocks)
        page_hits = re.findall(r":p(\d+):", merged)
        showing = re.search(r"showing pages (\d+-\d+)", merged)
        for call in batch:
            t_name = str(call.get("tool") or "").strip()
            t_args = call.get("args") or {}
            if t_name == "search_files" and page_hits:
                uniq_pages = list(dict.fromkeys(page_hits))[:3]
                parts.append(f"tìm thấy ở trang {', '.join(uniq_pages)}")
            elif t_name == "read_file" and showing:
                parts.append(f"đang đọc trang {showing.group(1)}")
            elif t_name == "read_file":
                fn = Path(str(t_args.get("path") or "")).name
                parts.append(f"đang đọc {fn or 'tài liệu'}")
            elif t_name == "project_overview":
                parts.append("đang quét cấu trúc thư mục")
            elif t_name == "list_dir":
                parts.append("đang xem danh sách file")
            else:
                parts.append(f"đang chạy {t_name}")
        return "; ".join(dict.fromkeys(parts)) or "đang kiểm tra tài liệu"

    def run_task(
        self,
        task: str,
        *,
        max_steps: int = 5,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        if not self.is_available(timeout=2.0):
            return {
                "status": "unavailable",
                "facts": f"Gemini Docker ({self.base_url}) không phản hồi trong 2s — hãy dùng trực tiếp agent_tools.",
                "tool_events": [],
            }
        tools = self.capability.registry.list_tools()
        tool_catalog = "\n".join(f"- {t.name}: {t.description}" for t in tools)
        system_prompt = (
            "Bạn là Gemini Tool & Vision Worker nội bộ chạy TRỰC TIẾP trên máy Windows local của người dùng.\n"
            "CHIẾN LƯỢC THÔNG MINH:\n"
            "1. Nếu cần hiểu một thư mục/đồ án: BƯỚC 1 LUÔN gọi `project_overview` (1 phát thấy ngay cây 3 tầng, file mới sửa nhất, git log).\n"
            "2. Nếu cần đọc/giảng một file PDF dài: BƯỚC 1 gọi `search_files(query='<từ khóa/chương>', path='<file.pdf>')` để tìm đúng số trang (`:p173:`), "
            "rồi BƯỚC 2 gọi `read_file(path='<file.pdf>', start_page=<trang>, end_page=<trang+3>)` để nhảy thẳng vào đúng trang nội dung (KHÔNG quét từ đầu, và KHÔNG cần đọc hết cả 20-30 trang của chương trong 1 lượt — chỉ cần 3-4 trang đầu hoặc đúng trang user hỏi rồi chốt `done` ngay để phản hồi nhanh).\n"
            "3. Có thể gọi NHIỀU tool cùng 1 lượt qua `tools` (vd đọc song song 2-3 file cốt lõi hoặc vừa search vừa đọc trang mục lục).\n"
            "4. Khi đã đủ dữ kiện thật, chốt ngay `done` bằng bản tóm tắt NGẮN GỌN, CHÍNH XÁC (chỉ nêu sự thật đã kiểm chứng, không đóng vai). "
            "Nếu là tài liệu/sách học, ghi rõ **số trang chính xác** (vd trang 173–175), **tiêu đề/câu hỏi thực tế trên trang đó**, và **ý cốt lõi/ví dụ dễ giảng** để Eris cầm tay chỉ việc.\n"
            f"Danh sách tool:\n{tool_catalog}\n\n"
            'Gọi 1 tool: {"tool": "<tên_tool>", "args": {...}}\n'
            'Hoặc gọi nhiều tool song song (tối đa 4): {"tools": [{"tool": "<tên>", "args": {...}}, ...]}\n'
            'Khi xong: {"done": true, "facts": "<tóm tắt ngắn gọn, chính xác, kèm số trang/tên file và ý cốt lõi đã đọc thật>"}'
        )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Yêu cầu cần kiểm tra: {task}"},
        ]
        tool_events: list[dict[str, Any]] = []

        steps = max(1, int(max_steps))
        for step_idx in range(steps):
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

            batch: list[dict[str, Any]] = []
            if parsed and isinstance(parsed.get("tools"), list):
                batch = [item for item in parsed["tools"][:4] if isinstance(item, dict) and isinstance(item.get("tool"), str)]
            elif parsed and isinstance(parsed.get("tool"), str):
                batch = [{"tool": parsed["tool"], "args": parsed.get("args") or {}}]

            if batch:
                result_blocks: list[str] = []
                image_blocks: list[dict[str, Any]] = []
                for call in batch:
                    t_name = str(call["tool"]).strip()
                    t_args = dict(call.get("args") or {})
                    res = self.capability.invoke_for_root(
                        arguments={"tool": t_name, "args": t_args},
                        event=None,
                        recent_history=(),
                    )
                    tool_events.append(dict(res))
                    out = str(res.get("output") or "")
                    cap_len = 4600 if t_name == "project_overview" else 2600
                    result_blocks.append(f"[{t_name}({json.dumps(t_args, ensure_ascii=False)})]\n{out[:cap_len]}")

                    shot_path = self._extract_screenshot_path(out) if t_name == "capture_screen" else None
                    if shot_path is not None:
                        try:
                            b64 = base64.b64encode(shot_path.read_bytes()).decode("ascii")
                            image_blocks.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
                        except Exception:
                            pass

                messages.append({"role": "assistant", "content": raw[:700]})
                merged_res = "\n\n".join(result_blocks)
                if callable(on_progress):
                    try:
                        on_progress(
                            {
                                "step": step_idx + 1,
                                "max_steps": steps,
                                "tools": [str(c.get("tool") or "") for c in batch],
                                "summary": self._summarize_batch_progress(batch, result_blocks),
                                "snippet": merged_res[:450],
                            }
                        )
                    except Exception:
                        pass
                remaining = steps - (step_idx + 1)
                budget_hint = (
                    f"\n[NGÂN SÁCH BƯỚC: còn {remaining} bước — hãy tổng hợp sớm nếu đã đủ dữ kiện]"
                    if remaining > 0
                    else "\n[HẾT NGÂN SÁCH TOOL — BẮT BUỘC tổng hợp ngay toàn bộ dữ kiện đã đọc thành {\"done\": true, \"facts\": \"...\"}, KHÔNG gọi thêm tool]"
                )
                if image_blocks:
                    messages.append(
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": f"[TOOL RESULTS]\n{merged_res}{budget_hint}"},
                                *image_blocks,
                            ],
                        }
                    )
                else:
                    messages.append({"role": "user", "content": f"[TOOL RESULTS]\n{merged_res}{budget_hint}"})
                continue

            return {"status": "ok", "facts": raw.strip(), "tool_events": tool_events}

        # Guaranteed final synthesis turn if the last step still ran tools
        try:
            final_raw = self._call_gemini(messages)
            final_parsed = self._extract_json(final_raw)
            if final_parsed and final_parsed.get("facts"):
                return {"status": "ok", "facts": str(final_parsed["facts"]).strip(), "tool_events": tool_events}
            if final_raw.strip():
                return {"status": "ok", "facts": final_raw.strip(), "tool_events": tool_events}
        except Exception:
            pass

        return {
            "status": "max_steps",
            "facts": "Đã chạm giới hạn bước worker; dữ kiện thu được:\n"
            + "\n".join(f"- {e.get('tool')}: {str(e.get('output', ''))[:300]}" for e in tool_events[-3:]),
            "tool_events": tool_events,
        }
