# -*- coding: utf-8 -*-
"""AgentToolsCapability — wires modern Machine Tools, Markdown SKILL.md, and MCP directly into real Eris."""
from __future__ import annotations

import json
import socket
import threading
import uuid
from pathlib import Path
from typing import Any, Mapping


class _NoopBody:
    def send_expression(self, emotion: str, *, motion: str = "", event_type: str = "studio_cue") -> None:
        del emotion, motion, event_type


class _NullSoul:
    def adjust(self, **kwargs: Any) -> str:
        return str(kwargs.get("expression") or "calm")


class _NullMemory:
    def save(self, content: str, *, kind: str = "fact", tags: str = "") -> int:
        del content, kind, tags
        return 0

    def search(self, query: str = "", *, limit: int = 5) -> list[dict[str, Any]]:
        del query, limit
        return []

    def update_profile(self, note: str) -> str:
        return f"Profile note queued: {note}"


class AgentToolsCapability:
    """First-class Root capability exposing machine tools, SKILL.md workflows, and MCP servers."""

    def __init__(
        self,
        *,
        workspace_root: Path | None = None,
        logger: Any = None,
        enable_mcp: bool = True,
        enable_ui_confirm: bool = False,
        autopilot: bool = False,
        godot_host: str = "127.0.0.1",
        godot_port: int = 4242,
        confirm_timeout_sec: float = 45.0,
    ) -> None:
        from runtime.agent_tools import (
            SkillManager,
            ToolRegistry,
            load_mcp_servers_into_registry,
            register_builtin_tools,
        )

        self.logger = logger
        self.enable_ui_confirm = bool(enable_ui_confirm)
        self.autopilot = bool(autopilot)
        self.godot_host = godot_host
        self.godot_port = int(godot_port)
        self.confirm_timeout_sec = max(1.0, float(confirm_timeout_sec))
        self._confirm_lock = threading.Lock()
        self._pending_confirms: dict[str, tuple[threading.Event, list[bool]]] = {}

        self.workspace_root = (workspace_root or Path(__file__).resolve().parents[3]).resolve()
        self.skills = SkillManager(Path(__file__).resolve().parents[1] / "agent_tools" / "skills")
        self.registry = ToolRegistry(workspace_root=self.workspace_root)
        register_builtin_tools(
            self.registry,
            memory=_NullMemory(),
            soul=_NullSoul(),
            skills=self.skills,
            body=_NoopBody(),
            scratch_dir=self.workspace_root / ".eris_home" / "scratch",
        )
        self.mcp_servers = (
            load_mcp_servers_into_registry(self.workspace_root / "config" / "mcp_servers.json", self.registry)
            if enable_mcp
            else []
        )

    def _emit_confirm_request(self, request_id: str, tool_name: str, tool_args: Mapping[str, Any]) -> None:
        preview = json.dumps(dict(tool_args), ensure_ascii=False)
        if len(preview) > 260:
            preview = preview[:260] + "..."
        payload = json.dumps(
            {
                "type": "agent_tool_confirm_request",
                "request_id": request_id,
                "tool": tool_name,
                "preview": preview,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.sendto(payload, (self.godot_host, self.godot_port))
        except OSError:
            pass

    def resolve_approval(self, request_id: str, approved: bool) -> bool:
        rid = str(request_id or "").strip()
        with self._confirm_lock:
            entry = self._pending_confirms.get(rid)
        if entry is None:
            return False
        ev, result_box = entry
        result_box.append(bool(approved))
        ev.set()
        return True

    def _request_ui_confirm(self, tool_name: str, tool_args: dict[str, Any]) -> bool:
        rid = f"tool_{uuid.uuid4().hex[:10]}"
        ev = threading.Event()
        result_box: list[bool] = []
        with self._confirm_lock:
            self._pending_confirms[rid] = (ev, result_box)
        try:
            self._emit_confirm_request(rid, tool_name, tool_args)
            if not ev.wait(timeout=self.confirm_timeout_sec):
                return False
            return bool(result_box and result_box[0])
        finally:
            with self._confirm_lock:
                self._pending_confirms.pop(rid, None)

    def invoke_for_root(self, *, arguments: Mapping[str, Any], event: Any, recent_history: Any) -> Mapping[str, Any]:
        del event, recent_history
        op = str(arguments.get("operation") or arguments.get("tool") or "list").strip()
        if op in {"list", "list_tools"}:
            return {
                "status": "ok",
                "tools": [
                    {"name": t.name, "description": t.description, "requires_confirm": t.requires_confirm}
                    for t in self.registry.list_tools()
                ],
                "skills": [{"name": s.name, "description": s.description} for s in self.skills.list_skills()],
                "mcp_servers": len(self.mcp_servers),
            }

        raw_args = arguments.get("args") or arguments.get("arguments")
        if isinstance(raw_args, Mapping):
            tool_args = dict(raw_args)
        else:
            tool_args = {
                str(k): v
                for k, v in arguments.items()
                if k not in {"operation", "tool", "args", "arguments"}
            }

        def _autopilot_approve(tool_name: str, args: dict[str, Any]) -> bool:
            preview = json.dumps(args, ensure_ascii=False)
            print(f"[Eris][Autopilot] {tool_name}({preview[:180]})", flush=True)
            return True

        if self.autopilot:
            confirm_cb = _autopilot_approve
        elif self.enable_ui_confirm:
            confirm_cb = self._request_ui_confirm
        else:
            confirm_cb = None
        output = self.registry.execute(op, tool_args, confirm_cb=confirm_cb)
        if output.startswith("Blocked:"):
            status = "blocked"
        elif output.startswith("Cancelled by user:"):
            status = "cancelled"
        elif output.startswith(("Error:", "Tool '")):
            status = "failed"
        else:
            status = "ok"
        return {
            "status": status,
            "tool": op,
            "output": output,
        }

    def close(self) -> None:
        for srv in self.mcp_servers:
            srv.close()


__all__ = ["AgentToolsCapability"]
