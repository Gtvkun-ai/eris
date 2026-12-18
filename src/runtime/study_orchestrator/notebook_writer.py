# -*- coding: utf-8 -*-
"""Living 3-Tier Markdown Notebook Writer for Eris Study Orchestrator.

Generates and continuously updates a clean, human-readable `.md` study notebook on disk
separated into the 3 cognitive tiers:
  1. 10% Core Mental Models (what truly needs to be understood from pain-point -> solution)
  2. 20% Concept Atlas & Personal Traps (comparisons, user's own wording, mistakes caught)
  3. 70% Reference Index (lookup-only details with exact PDF page numbers — never forced to memorize)
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from .learner import LEVELS


def slugify_name(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (text or "study").strip().lower()).strip("_")
    return slug[:48] or "study_notebook"


def render_living_notebook_markdown(state: dict[str, Any]) -> str:
    doc = state.get("document") or {}
    contract = state.get("learning_contract") or {}
    kmap = state.get("knowledge_map") or {}
    title = str(kmap.get("title") or doc.get("title") or "Phiên học cùng Eris")
    source_path = str(kmap.get("source_path") or doc.get("source_path") or "")
    total_pages = int(kmap.get("total_pages") or doc.get("total_pages") or 1)
    updated_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(state.get("updated_at") or time.time())))

    lines: list[str] = [
        f"# Sổ tay sống: {title}",
        "",
        f"> **Cập nhật lúc:** {updated_str} · **Tổng trang nguồn:** {total_pages}"
        + (f" · **Nguồn:** `{Path(source_path).name}`" if source_path else ""),
        "",
        "## 0. Hợp đồng học tập (Learning Contract)",
        f"- **Mục đích:** {contract.get('purpose') or 'Chưa chốt — Eris đang hỏi han người học'}",
        f"- **Hạn / Nhịp độ:** {contract.get('deadline') or 'Linh hoạt'} · **Năng lượng:** `{contract.get('energy') or 'normal'}`",
        f"- **Nền tảng hiện có:** {contract.get('prior_level') or 'Đang thăm dò'}",
    ]
    focus = contract.get("focus_chapters") or []
    if focus:
        lines.append(f"- **Vùng ưu tiên:** {', '.join(str(x) for x in focus)}")
    lines.append("")

    progress = state.get("learner") or {}
    if progress:
        lines.append("### Tiến độ theo khái niệm")
        for entry in progress.values():
            label = LEVELS[entry["level"]]
            lines.append(f"- **{entry['concept']}** · {label} · tr. {entry['page']}")
            quote = entry["events"][-1]["evidence"]
            if quote:
                lines.append(f"  > {quote}")
        lines.append("")

    # --- TIER 1: 10% CORE MENTAL MODELS ---
    core_items = kmap.get("core_10") or []
    lines.append("## 1. Tầng Lõi (10% — Cần hiểu thật bản chất, không học vẹt)")
    if core_items:
        for idx, item in enumerate(core_items, start=1):
            st = str(item.get("status") or "pending")
            mark = "✅" if st == "understood" else ("🔥" if st == "discussing" else "⬜")
            pg = f" *(Tr. {item['pages']})*" if item.get("pages") else ""
            lines.append(f"### {mark} {idx}. {item.get('title', '')}{pg}")
            if item.get("pain_point"):
                lines.append(f"- **Cơn đau gốc (tại sao cần nó?):** {item['pain_point']}")
            if item.get("core_idea"):
                lines.append(f"- **Bản chất cốt lõi:** {item['core_idea']}")
            if item.get("user_own_words"):
                lines.append(f"- **Cách bạn tự hiểu:** _{item['user_own_words']}_")
            if item.get("interview_trap"):
                lines.append(f"- **Bẫy hay bị vặn:** {item['interview_trap']}")
            lines.append("")
    else:
        lines.append("_Worker đang lọc ra 4–6 trục bản chất quan trọng nhất…_")
        lines.append("")

    # --- TIER 2: 20% ATLAS + LIVE NOTES + PERSONAL TRAPS ---
    atlas_items = kmap.get("atlas_20") or []
    live_notes = state.get("live_notes") or []
    gaps = [g for g in (state.get("knowledge_gaps") or []) if not g.get("resolved")]

    lines.append("## 2. Tầng Bản đồ & Bẫy cá nhân (20% — Nhìn qua để nối mạch)")
    if atlas_items:
        lines.append("| Mảng / Cặp so sánh | Điểm khác cốt lõi | Trang |")
        lines.append("|---|---|---|")
        for a in atlas_items:
            t = str(a.get("title") or "").replace("|", "/")
            s = str(a.get("summary") or "").replace("|", "/")
            p = str(a.get("pages") or "—")
            lines.append(f"| {t} | {s} | {p} |")
        lines.append("")

    if gaps:
        lines.append("### ⚠ Lỗi hay vấp (Eris ghi lại để nhắc nhẹ)")
        for g in gaps:
            lines.append(f"- **{g.get('topic', '')}**: {g.get('mistake', '')}")
        lines.append("")

    if live_notes:
        lines.append("### Ghi chú rút gọn trong lúc học cùng Eris")
        for n in live_notes:
            badge = str(n.get("tag") or "summary").upper()
            ref = f" (`{n['anchor_id']}`)" if n.get("anchor_id") else ""
            lines.append(f"- **[{badge}] {n.get('title', '')}**{ref}: {n.get('content', '')}")
        lines.append("")

    # --- TIER 3: 70% REFERENCE LOOKUP ---
    ref_items = kmap.get("reference_70") or []
    toc_items = doc.get("toc") or []
    lines.append("## 3. Tầng Tra cứu (70% — KHÔNG CẦN ÉP NHỚ, cần thì lật đúng trang)")
    if ref_items:
        for r in ref_items:
            pg = f" (Tr. {r['pages']})" if r.get("pages") else ""
            summary = f" — {r['summary']}" if r.get("summary") else ""
            lines.append(f"- **{r.get('title', '')}**{pg}{summary}")
        lines.append("")
    elif toc_items:
        for t in toc_items[:30]:
            lines.append(f"- Tr. {t.get('page', 1)} (`{t.get('anchor_id', '')}`): {t.get('section', '')}")
        lines.append("")
    else:
        lines.append("_Chưa có mục lục tra cứu._")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def save_living_notebook(state: dict[str, Any], *, notebooks_dir: Path) -> Path:
    notebooks_dir.mkdir(parents=True, exist_ok=True)
    existing = str(state.get("notebook_path") or "").strip()
    if existing:
        target = Path(existing)
    else:
        kmap = state.get("knowledge_map") or {}
        doc = state.get("document") or {}
        base = slugify_name(str(kmap.get("title") or doc.get("title") or state.get("session_id") or "eris_study"))
        target = notebooks_dir / f"{base}_notebook.md"
    content = render_living_notebook_markdown(state)
    target.write_text(content, encoding="utf-8")
    return target
