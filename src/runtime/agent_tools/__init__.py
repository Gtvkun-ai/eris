# -*- coding: utf-8 -*-
"""Modern Agent Tools, Markdown SKILL.md Loader, and MCP Stdio Bridge for Eris."""
from .mcp_client import MCPStdioServer, load_mcp_servers_into_registry
from .skills import SkillManager, SkillSpec
from .tools import ToolDef, ToolRegistry, register_builtin_tools

__all__ = [
    "MCPStdioServer",
    "SkillManager",
    "SkillSpec",
    "ToolDef",
    "ToolRegistry",
    "load_mcp_servers_into_registry",
    "register_builtin_tools",
]
