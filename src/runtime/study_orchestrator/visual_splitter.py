# -*- coding: utf-8 -*-
"""Auto-split Markdown tables & code blocks out of Eris's spoken text into a sleek Stage UI card.

Protects ElevenLabs TTS from reading raw `|---|---|` tables or code blocks aloud while
automatically popping up a clean, futuristic glassmorphism table/code card on the Interactive Stage.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\s*([\s\S]*?)```", re.MULTILINE)
_INLINE_TABLE_RE = re.compile(r"(\|[^|\n]+\|(?:\s*[^|\n]+\|)+\s*\|[\s:\-|]+\|[\s\S]+?\|)(?=\s*(?:[^|\n]*$|\n\n|$))")
_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")


@dataclass
class VisualSplitResult:
    spoken_vi: str
    spoken_ja: str
    has_visual: bool
    visual_title: str
    visual_html: str


def _is_separator_row(cells: list[str]) -> bool:
    return bool(cells) and all(_SEP_CELL_RE.match(c.strip()) for c in cells if c.strip())


def _parse_pipe_table(raw: str) -> tuple[list[str], list[list[str]]] | None:
    """Parse both normal multi-line Markdown tables and single-line collapsed tables from LLM output."""
    text = str(raw or "").strip()
    if "|" not in text:
        return None

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # Handle collapsed single-line tables like: "| A | B | |---|---| | 1 | 2 |"
    if len(lines) == 1 and "| |" in lines[0]:
        lines = [part.strip() for part in re.split(r"\|\s+\|", lines[0]) if part.strip()]
        lines = [("|" + ln if not ln.startswith("|") else ln) for ln in lines]
        lines = [(ln + "|" if not ln.endswith("|") else ln) for ln in lines]

    rows: list[list[str]] = []
    for ln in lines:
        if "|" not in ln:
            continue
        inner = ln.strip()
        if inner.startswith("|"):
            inner = inner[1:]
        if inner.endswith("|"):
            inner = inner[:-1]
        cells = [c.strip() for c in inner.split("|")]
        if len(cells) >= 2:
            rows.append(cells)

    if len(rows) < 2:
        return None
    sep_idx = next((i for i, r in enumerate(rows) if _is_separator_row(r)), -1)
    if sep_idx <= 0 or sep_idx >= len(rows) - 1:
        return None
    headers = rows[sep_idx - 1]
    body = [r for r in rows[sep_idx + 1 :] if not _is_separator_row(r)]
    if not headers or not body:
        return None
    return headers, body


def _render_table_html(headers: list[str], body: list[list[str]]) -> str:
    th = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    tr_list: list[str] = []
    for row in body:
        padded = [row[i] if i < len(row) else "" for i in range(len(headers))]
        tds = "".join(f"<td>{html.escape(c)}</td>" for c in padded)
        tr_list.append(f"<tr>{tds}</tr>")
    return f"<div class='table-wrap'><table><thead><tr>{th}</tr></thead><tbody>{''.join(tr_list)}</tbody></table></div>"


def _render_code_html(lang: str, code: str) -> str:
    safe_lang = html.escape(lang or "text")
    safe_code = html.escape(code.strip("\n"))
    return (
        "<div class='code-card'>"
        f"<div class='code-head'><span>{safe_lang.upper()}</span>"
        "<button type='button' class='copy-btn' onclick=\"navigator.clipboard.writeText(this.closest('.code-card').querySelector('code').textContent);this.textContent='Đã sao chép ✓';\">Sao chép</button>"
        "</div>"
        f"<pre><code>{safe_code}</code></pre>"
        "</div>"
    )


def _wrap_stage_document(title: str, lead_note: str, blocks_html: list[str]) -> str:
    safe_title = html.escape(title)
    safe_lead = html.escape(lead_note[:320])
    body_html = "\n".join(blocks_html)
    return f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 22px 24px 30px; min-height: 100vh;
    background: radial-gradient(circle at 18% 12%, #13203d 0%, #060913 60%, #04060c 100%);
    color: #e2e8f0; font-family: "Segoe UI", "Inter", system-ui, sans-serif;
  }}
  .card-header {{ margin-bottom: 16px; }}
  .kicker {{ font-size: 10px; font-weight: 700; letter-spacing: 0.14em; color: #38bdf8; text-transform: uppercase; }}
  h1 {{ margin: 4px 0 6px; font-size: 18px; font-weight: 650; }}
  .lead {{ margin: 0; font-size: 13px; color: #94a3b8; line-height: 1.5; }}
  .table-wrap {{
    overflow-x: auto; border-radius: 14px; margin: 14px 0;
    background: rgba(13, 20, 36, 0.78); backdrop-filter: blur(16px);
    border: 1px solid rgba(56, 189, 248, 0.28);
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.42);
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
  th {{
    text-align: left; padding: 12px 14px; font-size: 12px; letter-spacing: 0.04em;
    color: #7dd3fc; background: rgba(15, 23, 42, 0.9);
    border-bottom: 1px solid rgba(56, 189, 248, 0.25);
  }}
  td {{ padding: 11px 14px; border-bottom: 1px solid rgba(148, 163, 184, 0.12); line-height: 1.5; vertical-align: top; }}
  tr:last-child td {{ border-bottom: 0; }}
  tbody tr:nth-child(even) {{ background: rgba(30, 41, 59, 0.28); }}
  tbody tr:hover {{ background: rgba(56, 189, 248, 0.08); }}
  .code-card {{
    margin: 14px 0; border-radius: 14px; overflow: hidden;
    background: rgba(10, 15, 28, 0.9); border: 1px solid rgba(167, 139, 250, 0.3);
  }}
  .code-head {{
    display: flex; justify-content: space-between; align-items: center;
    padding: 8px 14px; background: rgba(15, 23, 42, 0.95);
    font-size: 11px; color: #a78bfa; font-family: "Cascadia Code", Consolas, monospace;
  }}
  .copy-btn {{
    border: 1px solid rgba(148, 163, 184, 0.28); background: rgba(30, 41, 59, 0.7);
    color: #e2e8f0; border-radius: 8px; padding: 4px 10px; font-size: 11px; cursor: pointer;
  }}
  pre {{ margin: 0; padding: 14px; overflow-x: auto; font-family: "Cascadia Code", Consolas, monospace; font-size: 12.8px; line-height: 1.55; }}
</style>
</head>
<body>
  <div class="card-header">
    <div class="kicker">ERIS VISUAL CARD · TÁCH TỪ LỜI GIẢNG</div>
    <h1>{safe_title}</h1>
    {"<p class='lead'>" + safe_lead + "</p>" if safe_lead else ""}
  </div>
  {body_html}
</body>
</html>"""


def _strip_visual_from_ja(speech_ja: str) -> str:
    if not speech_ja:
        return ""
    cleaned = _FENCE_RE.sub(" ", speech_ja)
    # Remove multi-pipe Markdown tables if leaked into Japanese TTS text
    cleaned = re.sub(r"\|[^\n]*\|[\s\S]*?\|", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def split_visual_blocks(say_text: str, speech_ja: str = "") -> VisualSplitResult:
    """Extract Markdown tables and fenced code blocks from `say_text` into a Stage HTML card."""
    text = str(say_text or "").strip()
    if not text:
        return VisualSplitResult("", speech_ja, False, "", "")

    blocks_html: list[str] = []
    block_kinds: list[str] = []

    def _replace_fence(m: re.Match[str]) -> str:
        lang = (m.group(1) or "").strip()
        body = (m.group(2) or "").strip()
        parsed_tbl = _parse_pipe_table(body)
        if parsed_tbl is not None:
            blocks_html.append(_render_table_html(*parsed_tbl))
            block_kinds.append("table")
        elif body:
            blocks_html.append(_render_code_html(lang, body))
            block_kinds.append("code")
        return " "

    remaining = _FENCE_RE.sub(_replace_fence, text)

    # Multi-line raw Markdown tables outside fences
    lines = remaining.splitlines()
    if len(lines) >= 3:
        kept_lines: list[str] = []
        i = 0
        while i < len(lines):
            if "|" in lines[i] and i + 1 < len(lines) and "|" in lines[i + 1]:
                chunk = [lines[i]]
                j = i + 1
                while j < len(lines) and "|" in lines[j]:
                    chunk.append(lines[j])
                    j += 1
                parsed = _parse_pipe_table("\n".join(chunk))
                if parsed is not None:
                    blocks_html.append(_render_table_html(*parsed))
                    block_kinds.append("table")
                    i = j
                    continue
            kept_lines.append(lines[i])
            i += 1
        remaining = "\n".join(kept_lines)

    # Collapsed single-line pipe tables (e.g. "| Col1 | Col2 | |---|---| | A | B |")
    if "|" in remaining and remaining.count("|") >= 6:
        start = remaining.find("|")
        end = remaining.rfind("|")
        if start != -1 and end > start:
            candidate = remaining[start : end + 1]
            parsed = _parse_pipe_table(candidate)
            if parsed is not None:
                blocks_html.append(_render_table_html(*parsed))
                block_kinds.append("table")
                remaining = (remaining[:start] + " " + remaining[end + 1 :]).strip()

    if not blocks_html:
        return VisualSplitResult(text, speech_ja, False, "", "")

    spoken_vi = re.sub(r"\n{3,}", "\n\n", remaining)
    spoken_vi = re.sub(r"[ \t]{2,}", " ", spoken_vi).strip(" \n:-—")
    if len(spoken_vi) < 8:
        spoken_vi = "Mình đã dựng bảng tóm tắt lên màn hình cho bạn dễ nhìn rồi nhé."

    spoken_ja = _strip_visual_from_ja(speech_ja)
    if not spoken_ja and speech_ja:
        spoken_ja = "画面にまとめて表示したよ、見てみて。"

    title = "Bảng tóm tắt trực quan" if "table" in block_kinds else "Mã nguồn / Ghi chú trực quan"
    visual_html = _wrap_stage_document(title, spoken_vi, blocks_html)
    return VisualSplitResult(
        spoken_vi=spoken_vi,
        spoken_ja=spoken_ja,
        has_visual=True,
        visual_title=title,
        visual_html=visual_html,
    )
