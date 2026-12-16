# -*- coding: utf-8 -*-
"""Modern Tool Registry + Built-in Machine Tools for Eris v2 (with safety confirmation tiers)."""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse


@dataclass
class ToolDef:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., str]
    requires_confirm: bool = False

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    def __init__(self, *, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()
        self._tools: dict[str, ToolDef] = {}

    def register(
        self,
        *,
        name: str,
        description: str,
        parameters: dict[str, Any],
        handler: Callable[..., str],
        requires_confirm: bool = False,
    ) -> None:
        self._tools[name] = ToolDef(
            name=name,
            description=description,
            parameters=parameters,
            handler=handler,
            requires_confirm=requires_confirm,
        )

    def get(self, name: str) -> ToolDef | None:
        return self._tools.get(name)

    def list_tools(self) -> list[ToolDef]:
        return list(self._tools.values())

    def openai_tools(self) -> list[dict[str, Any]]:
        return [t.to_openai_schema() for t in self._tools.values()]

    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        confirm_cb: Callable[[str, dict[str, Any]], bool] | None = None,
    ) -> str:
        tool = self._tools.get(name)
        if not tool:
            return f"Error: unknown tool '{name}'."
        if tool.requires_confirm:
            if confirm_cb is None:
                return f"Blocked: tool '{name}' requires user confirmation."
            if not confirm_cb(name, arguments):
                return f"Cancelled by user: tool '{name}' was not approved."
        try:
            res = tool.handler(**(arguments or {}))
            text = str(res)
            return text[:6000] + ("\n...[truncated]" if len(text) > 6000 else "")
        except Exception as exc:
            return f"Tool '{name}' failed: {type(exc).__name__}: {exc}"


def _active_window_title() -> str:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


def register_builtin_tools(
    registry: ToolRegistry,
    *,
    memory: Any,
    soul: Any,
    skills: Any,
    body: Any,
    scratch_dir: Path,
) -> None:
    root = registry.workspace_root

    def _resolve(path_str: str) -> Path:
        raw = str(path_str or "").strip().strip('"').strip("'")
        if raw.lower().startswith("file:"):
            parsed = urlparse(raw)
            decoded = unquote(parsed.path or "")
            if parsed.netloc and parsed.netloc.lower() != "localhost":
                raw = f"//{parsed.netloc}{decoded}"
            else:
                if re.match(r"^/[A-Za-z]:[\\/]", decoded):
                    decoded = decoded[1:]
                raw = decoded
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = (root / p).resolve()
        if not p.exists() and "%" in raw:
            alt_raw = unquote(raw)
            alt_p = Path(alt_raw).expanduser()
            if not alt_p.is_absolute():
                alt_p = (root / alt_p).resolve()
            if alt_p.exists():
                return alt_p
        if not p.exists() and p.parent.is_dir():
            norm_target = re.sub(r"[\s_\-]+", " ", p.name.lower()).strip()
            for sibling in p.parent.iterdir():
                if re.sub(r"[\s_\-]+", " ", sibling.name.lower()).strip() == norm_target:
                    return sibling
        return p

    def tool_project_overview(path: str = ".") -> str:
        """1-shot map of a project: 3-level tree, extension stats, 6 recently modified files, and 5 git commits."""
        target = _resolve(path)
        if not target.is_dir():
            return f"Not a directory: {target}"
        skip_dirs = {
            ".git", ".venv", "__pycache__", "node_modules", ".godot", "exports",
            "dist", "build", ".next", ".cache", ".pytest_cache", ".tmp_pytest",
            "bin", "obj", "data_Eris_windows_x86_64",
        }
        ext_counts: dict[str, int] = {}
        recent_files: list[tuple[float, str]] = []
        tree_lines: list[str] = []
        max_tree = 125

        for dirpath, dirnames, filenames in os.walk(target):
            rel_dir = Path(dirpath).relative_to(target)
            depth = 0 if str(rel_dir) == "." else len(rel_dir.parts)
            dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs and not d.startswith("."))
            if depth >= 3:
                dirnames[:] = []
            if depth > 0 and len(tree_lines) < max_tree:
                tree_lines.append(f"{'  ' * (depth - 1)}[DIR] {rel_dir.as_posix()}/")
            for fn in sorted(filenames):
                fp = Path(dirpath) / fn
                ext = fp.suffix.lower() or "(no_ext)"
                ext_counts[ext] = ext_counts.get(ext, 0) + 1
                rel_p = fp.relative_to(target).as_posix()
                try:
                    recent_files.append((fp.stat().st_mtime, rel_p))
                except OSError:
                    pass
                if depth <= 3 and len(tree_lines) < max_tree and ext in {
                    ".py", ".cs", ".js", ".ts", ".tsx", ".html", ".css", ".md", ".json", ".tscn", ".toml", ".bat",
                }:
                    tree_lines.append(f"{'  ' * depth}{rel_p}")

        recent_files.sort(key=lambda x: x[0], reverse=True)
        top_exts = ", ".join(f"{k}:{v}" for k, v in sorted(ext_counts.items(), key=lambda x: -x[1])[:8])
        recent_str = "\n".join(
            f"- {p} ({time.strftime('%Y-%m-%d %H:%M', time.localtime(mt))})"
            for mt, p in recent_files[:6]
        )
        git_log = ""
        if (target / ".git").exists():
            try:
                g = subprocess.run(
                    ["git", "log", "-5", "--oneline"],
                    cwd=str(target),
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if g.returncode == 0 and g.stdout.strip():
                    git_log = g.stdout.strip()
            except Exception:
                pass

        sections = [
            f"Project Overview: {target} (total files scanned: {sum(ext_counts.values())})",
            f"File types: {top_exts or 'none'}",
            "Recently modified:\n" + (recent_str or "- none"),
        ]
        if git_log:
            sections.append("Recent git commits:\n" + git_log)
        sections.append("Tree (up to 3 levels):\n" + "\n".join(tree_lines[:max_tree]))
        return "\n\n".join(sections)

    def tool_list_dir(path: str = ".") -> str:
        target = _resolve(path)
        if not target.is_dir():
            return f"Not a directory: {target}"
        entries = []
        for item in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:80]:
            tag = "[DIR]" if item.is_dir() else f"{item.stat().st_size}B"
            entries.append(f"{tag:>10}  {item.name}")
        return f"Directory {target}:\n" + "\n".join(entries)

    def _read_pdf_lines(
        target: Path,
        *,
        start_line: int,
        max_lines: int,
        page: int | None = None,
        start_page: int | None = None,
        end_page: int | None = None,
    ) -> str:
        try:
            from pypdf import PdfReader
        except ImportError:
            return f"PDF reader library (pypdf) is not installed; cannot read {target}"
        reader = PdfReader(str(target))
        total_pages = len(reader.pages)
        limit = max(1, min(250, int(max_lines)))

        # Direct page jump mode: instant access to specific page(s) without scanning from page 1
        if page is not None or start_page is not None or end_page is not None:
            sp = int(start_page if start_page is not None else (page if page is not None else 1))
            sp = max(1, min(total_pages, sp))
            ep = int(end_page if end_page is not None else (sp if page is not None else min(total_pages, sp + 2)))
            ep = max(sp, min(total_pages, min(ep, sp + 5)))  # cap at 6 pages per call
            lines: list[str] = []
            for p_num in range(sp, ep + 1):
                page_text = (reader.pages[p_num - 1].extract_text() or "").strip()
                lines.append(f"=== Page {p_num}/{total_pages} ===")
                if page_text:
                    lines.extend(ln for ln in page_text.splitlines() if ln.strip())
            s = max(1, int(start_line)) - 1
            slice_lines = lines[s : s + limit]
            numbered = [f"{s + idx + 1:>4}: {ln}" for idx, ln in enumerate(slice_lines)]
            return (
                f"PDF {target} (total {total_pages} pages, showing pages {sp}-{ep}, "
                f"lines {s + 1}-{s + len(slice_lines)} of {len(lines)}):\n" + "\n".join(numbered)
            )

        s = max(1, int(start_line)) - 1
        e = s + limit
        lines = []
        pages_scanned = 0
        for page_idx, pdf_page in enumerate(reader.pages, 1):
            pages_scanned = page_idx
            page_text = (pdf_page.extract_text() or "").strip()
            lines.append(f"=== Page {page_idx}/{total_pages} ===")
            if page_text:
                lines.extend(ln for ln in page_text.splitlines() if ln.strip())
            if len(lines) >= e:
                break
        slice_lines = lines[s:e]
        numbered = [f"{s + idx + 1:>4}: {ln}" for idx, ln in enumerate(slice_lines)]
        return (
            f"PDF {target} ({total_pages} pages, scanned up to page {pages_scanned}, "
            f"lines {s + 1}-{s + len(slice_lines)}):\n" + "\n".join(numbered)
        )

    def tool_read_file(
        path: str,
        start_line: int = 1,
        max_lines: int = 120,
        page: int | None = None,
        start_page: int | None = None,
        end_page: int | None = None,
    ) -> str:
        target = _resolve(path)
        if not target.is_file():
            return f"File not found: {target}"
        if target.suffix.lower() == ".pdf":
            return _read_pdf_lines(
                target,
                start_line=start_line,
                max_lines=max_lines,
                page=page,
                start_page=start_page,
                end_page=end_page,
            )
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, int(start_line)) - 1
        e = min(len(lines), s + max(1, min(250, int(max_lines))))
        numbered = [f"{i + 1:>4}: {lines[i]}" for i in range(s, e)]
        return f"File {target} (lines {s + 1}-{e} of {len(lines)}):\n" + "\n".join(numbered)

    def _search_pdf_file(fp: Path, pat: re.Pattern[str], *, limit: int) -> list[str]:
        try:
            from pypdf import PdfReader
        except ImportError:
            return []
        hits: list[str] = []
        try:
            reader = PdfReader(str(fp))
            for page_idx, page in enumerate(reader.pages, 1):
                for ln in (page.extract_text() or "").splitlines():
                    if pat.search(ln):
                        hits.append(f"{fp.name}:p{page_idx}: {ln.strip()[:140]}")
                        if len(hits) >= limit:
                            return hits
        except Exception:
            pass
        return hits

    def tool_search_files(query: str, path: str = ".", max_results: int = 25) -> str:
        target = _resolve(path)
        if not target.exists():
            return f"Path not found: {target}"
        pat = re.compile(re.escape(query), re.IGNORECASE)
        limit = max(1, min(50, int(max_results)))
        if target.is_file():
            if target.suffix.lower() == ".pdf":
                hits = _search_pdf_file(target, pat, limit=limit)
                return "\n".join(hits) if hits else f"No matches for '{query}' in PDF {target}."
            hits = []
            try:
                for idx, line in enumerate(target.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if pat.search(line):
                        hits.append(f"{target.name}:{idx}: {line.strip()[:140]}")
                        if len(hits) >= limit:
                            break
            except Exception:
                pass
            return "\n".join(hits) if hits else f"No matches for '{query}' in {target}."

        # Flexible filename matcher (treats spaces/underscores/hyphens interchangeably)
        norm_query = re.sub(r"[\s_\-]+", " ", query.strip().lower())
        hits: list[str] = []
        skip_dirs = {".git", ".venv", "__pycache__", "node_modules", ".godot", "exports"}
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for fn in filenames:
                fp = Path(dirpath) / fn
                rel = fp.relative_to(target) if fp.is_relative_to(target) else fp
                if norm_query and norm_query in re.sub(r"[\s_\-]+", " ", fn.lower()):
                    hits.append(f"[FILE] {rel}")
                    if len(hits) >= limit:
                        return "\n".join(hits)
                if not fn.endswith((".py", ".cs", ".md", ".json", ".js", ".html", ".css", ".txt", ".bat")):
                    continue
                try:
                    for idx, line in enumerate(fp.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                        if pat.search(line):
                            hits.append(f"{rel}:{idx}: {line.strip()[:140]}")
                            if len(hits) >= limit:
                                return "\n".join(hits)
                except Exception:
                    continue
        return "\n".join(hits) if hits else f"No matches for '{query}' under {target}."

    def tool_write_file(path: str, content: str) -> str:
        target = _resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} chars to {target}."

    _DANGEROUS_SHELL_RE = re.compile(
        r"(?i)(?:\bformat\s+[a-z]:|\bshutdown\b|\brestart-computer\b|\bclear-disk\b|"
        r"\brm\s+-rf\s+[/\\]|\bdel\s+/[sqf]+\s+[a-z]:\\|\bremove-item\b[^\n]*-recurse[^\n]*[a-z]:\\(?:\s|$))"
    )

    def tool_run_shell(command: str, timeout_sec: int = 20) -> str:
        if _DANGEROUS_SHELL_RE.search(command or ""):
            return "Blocked: catastrophic system command is disallowed even in autopilot mode."
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=max(2, min(60, int(timeout_sec))),
        )
        out = (res.stdout or "") + ("\n[STDERR]\n" + res.stderr if res.stderr else "")
        return f"exit={res.returncode}\n{out.strip()}"

    def tool_capture_screen() -> str:
        title = _active_window_title()
        scratch_dir.mkdir(parents=True, exist_ok=True)
        out_path = scratch_dir / f"screen_{int(time.time())}.png"
        try:
            import mss
            from PIL import Image

            with mss.mss() as sct:
                mon = sct.monitors[1]
                shot = sct.grab(mon)
                img = Image.frombytes("RGB", shot.size, shot.rgb)
                img.thumbnail((1280, 720))
                img.save(out_path)
            return f"Active window: '{title or 'unknown'}' | Screenshot saved: {out_path} ({img.size[0]}x{img.size[1]})"
        except Exception as exc:
            return f"Active window: '{title or 'unknown'}' | Screenshot failed: {exc}"

    def tool_fetch_url(url: str) -> str:
        import requests

        resp = requests.get(url, timeout=12, headers={"User-Agent": "ErisV2-Agent/2.0"})
        resp.raise_for_status()
        text = re.sub(r"<script[^>]*>.*?</script>", " ", resp.text, flags=re.S | re.I)
        text = re.sub(r"<style[^>]*>.*?</style>", " ", text, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        text = " ".join(text.split())
        return f"HTTP {resp.status_code} ({url}):\n{text[:3500]}"

    def tool_memory_save(content: str, kind: str = "fact", tags: str = "") -> str:
        row_id = memory.save(content, kind=kind, tags=tags)
        return f"Saved memory #{row_id} ({kind}): {content}"

    def tool_memory_search(query: str = "", limit: int = 5) -> str:
        rows = memory.search(query, limit=limit)
        if not rows:
            return "No matching memories found."
        return json.dumps(rows, ensure_ascii=False, indent=2)

    def tool_update_profile(note: str) -> str:
        return memory.update_profile(note)

    def tool_read_skill(name: str) -> str:
        return skills.read_skill(name)

    def tool_set_expression(emotion: str, motion: str = "") -> str:
        chosen = soul.adjust(expression=emotion)
        body.send_expression(chosen, motion=motion)
        return f"Live2D expression set to '{chosen}' (motion='{motion}')."

    registry.register(
        name="project_overview",
        description="Quét nhanh toàn cảnh một thư mục/đồ án trong 1 bước: cây 3 tầng (đã lọc rác), thống kê loại file, 6 file mới sửa nhất và 5 commit git gần nhất.",
        parameters={"type": "object", "properties": {"path": {"type": "string", "default": "."}}},
        handler=tool_project_overview,
    )
    registry.register(
        name="list_dir",
        description="Liệt kê file và thư mục tại một đường dẫn trên máy.",
        parameters={"type": "object", "properties": {"path": {"type": "string", "default": "."}}},
        handler=tool_list_dir,
    )
    registry.register(
        name="read_file",
        description="Đọc nội dung file văn bản, code hoặc PDF trên máy (hỗ trợ file:///..., với PDF hỗ trợ nhảy thẳng bằng `page` hoặc `start_page`/`end_page`).",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer", "default": 1},
                "max_lines": {"type": "integer", "default": 120},
                "page": {"type": "integer", "description": "Số trang PDF cần đọc trực tiếp (1-based)."},
                "start_page": {"type": "integer", "description": "Trang PDF bắt đầu (1-based)."},
                "end_page": {"type": "integer", "description": "Trang PDF kết thúc (tối đa 6 trang/lượt)."},
            },
            "required": ["path"],
        },
        handler=tool_read_file,
    )
    registry.register(
        name="search_files",
        description="Tìm chuỗi từ khóa trong file code/tài liệu, trong một file PDF cụ thể, hoặc tìm tên file trong thư mục.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "path": {"type": "string", "default": "."},
                "max_results": {"type": "integer", "default": 25},
            },
            "required": ["query"],
        },
        handler=tool_search_files,
    )
    registry.register(
        name="write_file",
        description="Tạo hoặc ghi đè file trên máy (cần người dùng xác nhận).",
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
        handler=tool_write_file,
        requires_confirm=True,
    )
    registry.register(
        name="run_shell",
        description="Chạy một lệnh PowerShell trên máy (cần người dùng xác nhận).",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_sec": {"type": "integer", "default": 20},
            },
            "required": ["command"],
        },
        handler=tool_run_shell,
        requires_confirm=True,
    )
    registry.register(
        name="capture_screen",
        description="Xem tên cửa sổ đang mở và chụp ảnh màn hình hiện tại của người dùng.",
        parameters={"type": "object", "properties": {}},
        handler=tool_capture_screen,
    )
    registry.register(
        name="fetch_url",
        description="Tải và đọc nội dung văn bản từ một URL trên web.",
        parameters={"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
        handler=tool_fetch_url,
    )
    registry.register(
        name="memory_save",
        description="Lưu một sự kiện, sở thích hoặc ghi chú quan trọng vào ký ức dài hạn.",
        parameters={
            "type": "object",
            "properties": {
                "content": {"type": "string"},
                "kind": {"type": "string", "default": "fact"},
                "tags": {"type": "string", "default": ""},
            },
            "required": ["content"],
        },
        handler=tool_memory_save,
    )
    registry.register(
        name="memory_search",
        description="Tìm kiếm trong ký ức dài hạn (SQLite FTS5).",
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string", "default": ""}, "limit": {"type": "integer", "default": 5}},
        },
        handler=tool_memory_search,
    )
    registry.register(
        name="update_profile",
        description="Thêm một dòng mới vào hồ sơ sống user_profile.md về người dùng.",
        parameters={"type": "object", "properties": {"note": {"type": "string"}}, "required": ["note"]},
        handler=tool_update_profile,
    )
    registry.register(
        name="read_skill",
        description="Đọc hướng dẫn chi tiết của một Skill (SKILL.md) trước khi thực hiện tác vụ chuyên biệt.",
        parameters={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
        handler=tool_read_skill,
    )
    registry.register(
        name="set_expression",
        description="Đổi biểu cảm gương mặt Live2D của Eris (calm, warm, curious, skeptical, smirk_disdain, sad_empathy, yan_warning, crying_tears).",
        parameters={
            "type": "object",
            "properties": {"emotion": {"type": "string"}, "motion": {"type": "string", "default": ""}},
            "required": ["emotion"],
        },
        handler=tool_set_expression,
    )
