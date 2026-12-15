# -*- coding: utf-8 -*-
"""Verify AgentToolsCapability (MCP, SKILL.md, machine tools, and UI approval flow)."""
from __future__ import annotations

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from runtime.capabilities.agent_tools import AgentToolsCapability


def test_agent_tools_read_skills_and_approval_flow(tmp_path: Path) -> None:
    cap = AgentToolsCapability(workspace_root=ROOT, enable_mcp=False, enable_ui_confirm=False)
    listed = cap.invoke_for_root(arguments={"tool": "list"}, event=None, recent_history=())
    assert listed["status"] == "ok"
    tool_names = {t["name"] for t in listed["tools"]}
    assert {"list_dir", "read_file", "search_files", "capture_screen", "read_skill"}.issubset(tool_names)
    skill_names = {s["name"] for s in listed["skills"]}
    assert {"code-helper", "studio-director"}.issubset(skill_names)

    res = cap.invoke_for_root(
        arguments={"tool": "read_file", "args": {"path": "Eris.csproj", "max_lines": 10}},
        event=None,
        recent_history=(),
    )
    assert res["status"] == "ok"
    assert "Godot.NET.Sdk" in res["output"]

    skill_res = cap.invoke_for_root(
        arguments={"tool": "read_skill", "args": {"name": "code-helper"}},
        event=None,
        recent_history=(),
    )
    assert skill_res["status"] == "ok"
    assert "Quy trình hỗ trợ code" in skill_res["output"]

    blocked = cap.invoke_for_root(
        arguments={"tool": "write_file", "args": {"path": str(tmp_path / "x.txt"), "content": "no"}},
        event=None,
        recent_history=(),
    )
    assert blocked["status"] == "blocked"
    assert not (tmp_path / "x.txt").exists()

    ui_cap = AgentToolsCapability(workspace_root=tmp_path, enable_mcp=False, enable_ui_confirm=True, confirm_timeout_sec=5.0)
    captured_ids: list[str] = []

    def fake_emit(rid: str, _tool: str, _args):
        captured_ids.append(rid)
        threading.Timer(0.05, lambda: ui_cap.resolve_approval(rid, True)).start()

    ui_cap._emit_confirm_request = fake_emit  # type: ignore[method-assign]
    approved = ui_cap.invoke_for_root(
        arguments={"tool": "write_file", "args": {"path": "approved.txt", "content": "hello_v2"}},
        event=None,
        recent_history=(),
    )
    assert approved["status"] == "ok"
    assert len(captured_ids) == 1
    assert (tmp_path / "approved.txt").read_text(encoding="utf-8") == "hello_v2"

    cap.close()
    ui_cap.close()
