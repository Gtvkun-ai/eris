# -*- coding: utf-8 -*-
"""Multi-format Document Ingestor (.md, .txt, .pdf, .docx) -> Line-Level Anchors.

Produces clean, stable `DocAnchor` items with page number, section heading, line number,
and semantic kind so the Stage UI can spotlight exact lines and verify user reading progress.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass
class DocAnchor:
    anchor_id: str
    page: int
    line_no: int
    section: str
    kind: str  # heading | rule | bullet | table | paragraph
    text: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class IngestedDocument:
    doc_id: str
    title: str
    source_path: str
    total_pages: int
    anchors: list[DocAnchor]
    toc: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "source_path": self.source_path,
            "total_pages": self.total_pages,
            "anchor_count": len(self.anchors),
            "toc": self.toc,
            "anchors": [a.to_dict() for a in self.anchors],
        }


_HEADING_MD_RE = re.compile(r"^\s{0,3}(#{1,4})\s+(.+?)\s*#*\s*$")
_NUMBERED_HEADING_RE = re.compile(r"^(?:(?:Phần|Chương|Mục|Câu)\s+\d+|(?:\d+[A-Z]?\.\s+[A-ZÀ-Ỹ]))")
_BULLET_RE = re.compile(r"^\s*(?:[-*•–]|\d+[.)])\s+(.+)$")
_RULE_KEYWORDS = ("công thức", "quy tắc", "mẹo", "bẫy", "lưu ý", "căn cứ", "điều ", "khoản ", "mẫu câu")


def _classify_line(raw: str) -> tuple[str, str]:
    line = raw.strip()
    md = _HEADING_MD_RE.match(line)
    if md:
        return "heading", md.group(2).strip()
    if "|" in line and line.count("|") >= 2:
        if re.fullmatch(r"[\s|:\-]+", line):
            return "skip", ""
        return "table", line
    if _NUMBERED_HEADING_RE.match(line) and len(line) <= 110:
        return "heading", line
    b = _BULLET_RE.match(line)
    if b:
        content = b.group(1).strip()
        lower = content.lower()
        if any(k in lower for k in _RULE_KEYWORDS):
            return "rule", content
        return "bullet", content
    lower = line.lower()
    if any(k in lower for k in _RULE_KEYWORDS):
        return "rule", line
    return "paragraph", line


def _extract_pages_from_pdf(path: Path) -> list[tuple[int, str]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf is required to ingest PDF files") from exc
    reader = PdfReader(str(path))
    pages: list[tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = page.extract_text() or ""
        pages.append((idx, txt))
    return pages


def _extract_pages_from_docx(path: Path) -> list[tuple[int, str]]:
    # Zero-dependency DOCX reader using stdlib zipfile + XML.
    with zipfile.ZipFile(path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines: list[str] = []
    for para in root.findall(".//w:p", ns):
        texts = [node.text for node in para.findall(".//w:t", ns) if node.text]
        joined = "".join(texts).strip()
        if joined:
            lines.append(joined)
    return [(1, "\n".join(lines))]


def ingest_document(path_or_text: str | Path, *, title: str | None = None, max_anchors: int = 260) -> IngestedDocument:
    """Ingest a file (.md, .txt, .pdf, .docx) or raw markdown text into line-level DocAnchors."""
    source_path = ""
    doc_title = title or "Tài liệu học tập"
    pages: list[tuple[int, str]] = []

    p = Path(str(path_or_text))
    if not isinstance(path_or_text, str) or (len(str(path_or_text)) < 260 and "\n" not in str(path_or_text) and p.is_file()):
        resolved = p.resolve()
        source_path = str(resolved)
        doc_title = title or resolved.stem.replace("_", " ").replace("-", " ").strip()
        suffix = resolved.suffix.lower()
        if suffix == ".pdf":
            pages = _extract_pages_from_pdf(resolved)
        elif suffix == ".docx":
            pages = _extract_pages_from_docx(resolved)
        else:
            pages = [(1, resolved.read_text(encoding="utf-8", errors="replace"))]
    else:
        pages = [(1, str(path_or_text))]

    anchors: list[DocAnchor] = []
    toc: list[dict[str, Any]] = []
    current_section = doc_title
    global_line = 0

    for page_no, page_text in pages:
        for raw_line in page_text.replace("\r\n", "\n").split("\n"):
            stripped = raw_line.strip()
            if not stripped:
                continue
            kind, cleaned = _classify_line(stripped)
            if kind == "skip" or not cleaned:
                continue
            global_line += 1
            anchor_id = f"p{page_no}_l{global_line:03d}"
            if kind == "heading":
                current_section = cleaned[:90]
                toc.append({"anchor_id": anchor_id, "page": page_no, "section": current_section})
            anchors.append(
                DocAnchor(
                    anchor_id=anchor_id,
                    page=page_no,
                    line_no=global_line,
                    section=current_section,
                    kind=kind,
                    text=cleaned[:600],
                )
            )
            if len(anchors) >= max_anchors:
                break
        if len(anchors) >= max_anchors:
            break

    doc_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", doc_title.lower()).strip("_")[:40] or "study_doc"
    return IngestedDocument(
        doc_id=doc_id,
        title=doc_title,
        source_path=source_path,
        total_pages=max(1, len(pages)),
        anchors=anchors,
        toc=toc[:40],
    )
