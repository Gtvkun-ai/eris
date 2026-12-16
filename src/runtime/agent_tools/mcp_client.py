# -*- coding: utf-8 -*-
"""Minimal MCP (Model Context Protocol) Stdio JSON-RPC 2.0 Client Bridge.

Reads `config/mcp_servers.json` and dynamically registers external MCP tools into Eris's ToolRegistry.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any


class MCPStdioServer:
    def __init__(self, name: str, command: list[str], env: dict[str, str] | None = None) -> None:
        self.name = name
        self.command = command
        self.env = env or {}
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._req_id = 0

    def start(self) -> list[dict[str, Any]]:
        full_env = {**os.environ, **self.env}
        self._proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=full_env,
        )
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "eris-v2", "version": "2.0.0"},
            },
        )
        self._notify("notifications/initialized", {})
        res = self._rpc("tools/list", {})
        return list(res.get("tools") or [])

    def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> str:
        res = self._rpc("tools/call", {"name": tool_name, "arguments": arguments})
        content = res.get("content") or []
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
        return "\n".join(parts).strip() or json.dumps(res, ensure_ascii=False)

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        if not self._proc or not self._proc.stdin:
            return
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        self._proc.stdin.write(json.dumps(msg) + "\n")
        self._proc.stdin.flush()

    def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if not self._proc or not self._proc.stdin or not self._proc.stdout:
                raise RuntimeError(f"MCP server '{self.name}' is not running")
            self._req_id += 1
            rid = self._req_id
            req = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
            self._proc.stdin.write(json.dumps(req) + "\n")
            self._proc.stdin.flush()
            while True:
                line = self._proc.stdout.readline()
                if not line:
                    raise RuntimeError(f"MCP server '{self.name}' closed stdout")
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if data.get("id") == rid:
                    if "error" in data:
                        raise RuntimeError(f"MCP error: {data['error']}")
                    return dict(data.get("result") or {})

    def close(self) -> None:
        if self._proc:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None


def load_mcp_servers_into_registry(config_path: Path, registry: Any) -> list[MCPStdioServer]:
    """Attach any enabled MCP servers listed in config/mcp_servers.json."""
    if not config_path.is_file():
        return []
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return []

    workspace_root = config_path.resolve().parent.parent
    servers: list[MCPStdioServer] = []
    for name, spec in (cfg.get("mcpServers") or {}).items():
        if not isinstance(spec, dict) or spec.get("disabled"):
            continue
        cmd = str(spec.get("command") or "")
        if cmd == "${PYTHON}":
            cmd = sys.executable
        args = [str(a).replace("${WORKSPACE}", str(workspace_root)) for a in (spec.get("args") or [])]
        if not cmd:
            continue
        requires_confirm = bool(spec.get("requires_confirm", True))
        srv = MCPStdioServer(name=str(name), command=[cmd, *args], env=spec.get("env"))
        try:
            tools = srv.start()
            for t in tools:
                t_name = str(t.get("name") or "")
                if not t_name:
                    continue
                full_name = f"mcp_{name}_{t_name}"
                desc = str(t.get("description") or f"MCP tool {t_name} from {name}")
                schema = t.get("inputSchema") or {"type": "object", "properties": {}}
                registry.register(
                    name=full_name,
                    description=desc,
                    parameters=schema,
                    requires_confirm=requires_confirm,
                    handler=lambda _srv=srv, _tn=t_name, **kw: _srv.call_tool(_tn, kw),
                )
            servers.append(srv)
        except Exception as exc:
            print(f"[ErisV2][MCP] Skipped '{name}': {exc}", flush=True)
            srv.close()
    return servers
