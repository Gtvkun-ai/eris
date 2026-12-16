# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from runtime.agent_tools.mcp_client import MCPStdioServer, load_mcp_servers_into_registry
from runtime.agent_tools.tools import ToolRegistry


def _http_json(url: str, payload: dict | None = None) -> dict:
    if payload is None:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return json.loads(resp.read().decode("utf-8"))
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        return json.loads(resp.read().decode("utf-8"))


def test_interactive_stage_mcp_end_to_end() -> None:
    srv = MCPStdioServer(
        name="eris_stage",
        command=[sys.executable, str(ROOT / "tools" / "interactive_stage" / "server.py"), "--port", "0"],
        env={"ERIS_STAGE_NO_AUTOLAUNCH": "1"},
    )
    try:
        tools = srv.start()
        names = {t["name"] for t in tools}
        assert {"stage_show", "stage_update", "stage_ask", "stage_state", "stage_hide"} <= names

        show_res = json.loads(
            srv.call_tool(
                "stage_show",
                {
                    "scene": "pendulum",
                    "params": {"length": 2.2, "angle_deg": 42},
                    "question": "Nếu tăng chiều dài dây L lên 4 lần thì chu kỳ T đổi thế nào?",
                    "choices": ["Tăng 2 lần", "Tăng 4 lần", "Không đổi"],
                    "hint": "T = 2π√(L/g)",
                },
            )
        )
        assert show_res["ok"] is True
        assert show_res["scene"] == "pendulum"
        assert show_res["params"]["length"] == 2.2
        base_url = show_res["url"].rstrip("/")

        # Verify UI assets and live state endpoint
        with urllib.request.urlopen(f"{base_url}/", timeout=3) as resp:
            html = resp.read().decode("utf-8")
            assert "Eris · Interactive Stage" in html

        # Update parameter live
        upd_res = json.loads(srv.call_tool("stage_update", {"params": {"length": 2.8}}))
        assert upd_res["ok"] is True
        assert upd_res["params"]["length"] == 2.8

        # Simulate user dragging slider and picking an answer in the UI
        interact_res = _http_json(
            f"{base_url}/api/interact",
            {"kind": "answer", "choice": "Tăng 2 lần", "params": {"length": 3.0}},
        )
        assert interact_res["ok"] is True

        # Eris reads back the 2-way state
        state_res = json.loads(srv.call_tool("stage_state", {"clear_events": True}))
        assert state_res["params"]["length"] == 3.0
        assert state_res["prompt"]["selected_choice"] == "Tăng 2 lần"
        assert len(state_res["user_events"]) == 1

        # Hide stage
        hide_res = json.loads(srv.call_tool("stage_hide", {}))
        assert hide_res["ok"] is True
        assert hide_res["visible"] is False
    finally:
        srv.close()


def test_mcp_registry_loads_eris_stage_without_confirm(tmp_path: Path) -> None:
    cfg = tmp_path / "config" / "mcp_servers.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "eris_stage": {
                        "disabled": False,
                        "requires_confirm": False,
                        "command": "${PYTHON}",
                        "args": [str(ROOT / "tools" / "interactive_stage" / "server.py"), "--port", "0"],
                        "env": {"ERIS_STAGE_NO_AUTOLAUNCH": "1"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    registry = ToolRegistry(workspace_root=ROOT)
    servers = load_mcp_servers_into_registry(cfg, registry)
    try:
        assert len(servers) == 1
        tool = registry.get("mcp_eris_stage_stage_show")
        assert tool is not None
        assert tool.requires_confirm is False
        out = json.loads(registry.execute("mcp_eris_stage_stage_show", {"scene": "wave"}))
        assert out["ok"] is True
        assert out["scene"] == "wave"
    finally:
        for s in servers:
            s.close()
