# -*- coding: utf-8 -*-
"""AgentToolsCapability — wires modern Machine Tools, Markdown SKILL.md, and MCP directly into real Eris."""
from __future__ import annotations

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
    ) -> None:
        from runtime.agent_tools import (
            SkillManager,
            ToolRegistry,
            load_mcp_servers_into_registry,
            register_builtin_tools,
        )

        self.logger = logger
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

        # Safe by default: write_file / run_shell / MCP mutating tools stay blocked without explicit confirmation
        output = self.registry.execute(op, tool_args, confirm_cb=None)
        status = "blocked" if output.startswith("Blocked:") else ("failed" if output.startswith(("Error:", "Tool '")) else "ok")
        return {
            "status": status,
            "tool": op,
            "output": output,
        }

    def close(self) -> None:
        for srv in self.mcp_servers:
            srv.close()


__all__ = ["AgentToolsCapability"]
