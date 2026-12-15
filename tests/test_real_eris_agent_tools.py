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
    cap.close()
