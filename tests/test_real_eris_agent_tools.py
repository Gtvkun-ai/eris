# -*- coding: utf-8 -*-
"""Verify real Eris RootCapabilityRegistry + AgentToolsCapability (MCP, SKILL.md, machine tools)."""
from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from runtime.ai_orchestrated.orchestrator import _ensure_root_capability_registry
from runtime.conversation.tool_guides import TOOL_GUIDES, read_tool_guide


def test_tool_guides_cleaned_and_agent_tools_present() -> None:
    assert "tutor" not in TOOL_GUIDES
    assert "canvas" not in TOOL_GUIDES
    guide = read_tool_guide("agent_tools")
    assert guide["status"] == "found"
    assert "MCP" in guide["documentation"]


def test_real_orchestrator_registers_agent_tools_capability(tmp_path: Path) -> None:
    host = types.SimpleNamespace(logger=None, action_executor=None)
    registry = _ensure_root_capability_registry(host)

    # Verify capability registered on real host & works end-to-end
    cap = host.agent_tools_capability
    listed = cap.invoke_for_root(arguments={"tool": "list"}, event=None, recent_history=())
    assert listed["status"] == "ok"
    tool_names = {t["name"] for t in listed["tools"]}
    assert {"list_dir", "read_file", "search_files", "capture_screen", "read_skill"}.issubset(tool_names)
    skill_names = {s["name"] for s in listed["skills"]}
    assert {"code-helper", "studio-director"}.issubset(skill_names)

    # Read a real project file via Eris's capability
    res = cap.invoke_for_root(
        arguments={"tool": "read_file", "args": {"path": "Eris.csproj", "max_lines": 10}},
        event=None,
        recent_history=(),
    )
    assert res["status"] == "ok"
    assert "Godot.NET.Sdk" in res["output"]

    # Read a SKILL.md workflow
    skill_res = cap.invoke_for_root(
        arguments={"tool": "read_skill", "args": {"name": "code-helper"}},
        event=None,
        recent_history=(),
    )
    assert skill_res["status"] == "ok"
    assert "Quy trình hỗ trợ code" in skill_res["output"]

    # Mutating tools must stay blocked without explicit user confirmation
    blocked = cap.invoke_for_root(
        arguments={"tool": "write_file", "args": {"path": str(tmp_path / "x.txt"), "content": "no"}},
        event=None,
        recent_history=(),
    )
    assert blocked["status"] == "blocked"
    assert not (tmp_path / "x.txt").exists()

    # Interactive UI confirmation flow: approve in background thread -> file gets written
    import threading
    from runtime.capabilities.agent_tools import AgentToolsCapability

    ui_cap = AgentToolsCapability(workspace_root=tmp_path, enable_mcp=False, enable_ui_confirm=True, confirm_timeout_sec=5.0)
    captured_ids: list[str] = []

    def fake_emit(rid: str, _tool: str, _args):
        captured_ids.append(rid)
        threading.Timer(0.05, lambda: ui_cap.resolve_approval(rid, True)).start()

    ui_cap._emit_confirm_request = fake_emit  # type: ignore[method-assign]
    approved = ui_cap.invoke_for_root(
        arguments={"tool": "write_file", "args": {"path": "approved.txt", "content": "hello_v1"}},
        event=None,
        recent_history=(),
    )
    assert approved["status"] == "ok"
    assert len(captured_ids) == 1
    assert (tmp_path / "approved.txt").read_text(encoding="utf-8") == "hello_v1"

    cap.close()
    ui_cap.close()
