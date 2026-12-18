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


_CHAPTER_RE = re.compile(
    r"^(?:CHAPTER|CHƯƠNG|PHẦN|MODULE|UNIT)\s+(\d+)\s*[:.\-–]?\s*(.*)$",
    re.IGNORECASE,
)


_PDF_READER_CACHE: dict[str, tuple[float, Any]] = {}
_PDF_PAGE_TEXT_CACHE: dict[tuple[str, int, int], str] = {}


def _get_cached_pdf_reader(path: Path) -> Any:
    from pypdf import PdfReader

    key = str(path.resolve())
    mtime = path.stat().st_mtime
    cached = _PDF_READER_CACHE.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    reader = PdfReader(key)
    if len(_PDF_READER_CACHE) > 4:
        _PDF_READER_CACHE.clear()
        _PDF_PAGE_TEXT_CACHE.clear()
    _PDF_READER_CACHE[key] = (mtime, reader)
    return reader


def get_pdf_page_text(path: str | Path, page: int, *, max_chars: int = 900) -> str:
    """Fast (<5ms cached) extraction of the real text printed on a specific 1-based PDF page."""
    p = Path(str(path))
    if not p.is_file() or p.suffix.lower() != ".pdf":
        return ""
    key = (str(p.resolve()), p.stat().st_mtime_ns, int(page))
    if key in _PDF_PAGE_TEXT_CACHE:
        return _PDF_PAGE_TEXT_CACHE[key][:max_chars]
    try:
        reader = _get_cached_pdf_reader(p)
        if page < 1 or page > len(reader.pages):
            return ""
        raw = reader.pages[page - 1].extract_text() or ""
        cleaned = "\n".join(ln.strip() for ln in raw.replace("\r\n", "\n").splitlines() if ln.strip())
        _PDF_PAGE_TEXT_CACHE[key] = cleaned
        return cleaned[:max_chars]
    except Exception:
        return ""


def pdf_page_count(path: str | Path) -> int:
    try:
        return len(_get_cached_pdf_reader(Path(path)).pages)
    except Exception:
        return 0


def get_pdf_nearby_map(path: str | Path, center_page: int, *, before: int = 1, after: int = 5) -> list[str]:
    """Return compact 1-line summaries of nearby pages so Eris knows exact page locations without guessing."""
    p = Path(str(path))
    if not p.is_file() or p.suffix.lower() != ".pdf":
        return []
    try:
        reader = _get_cached_pdf_reader(p)
        total = len(reader.pages)
    except Exception:
        return []
    lo = max(1, int(center_page) - before)
    hi = min(total, int(center_page) + after)
    out: list[str] = []
    for pg in range(lo, hi + 1):
        txt = get_pdf_page_text(p, pg, max_chars=260)
        if not txt:
            continue
        lines = [ln for ln in txt.splitlines() if len(ln) >= 4]
        head = ""
        for idx, ln in enumerate(lines[:6]):
            if "?" in ln or ln.isupper() or ":" in ln[:35]:
                if len(ln) < 28 and idx > 0:
                    head = f"{lines[idx - 1]} {ln}"
                else:
                    head = ln
                break
        if not head and lines:
            head = " ".join(lines[:2])
        out.append(f"p.{pg}: {head[:96]}")
    return out


def find_quote_page_in_pdf(
    path: str | Path, quote: str, *, hint_page: int = 1, radius: int = 18,
    bounds: tuple[int, int] | None = None,
) -> int | None:
    """Verify which real PDF page actually contains `quote` near `hint_page` (prevents wrong-page highlights)."""
    p = Path(str(path))

    def normalize(value: str) -> str:
        return re.sub(r"[\W_]+", " ", value.lower()).strip()

    q_norm = normalize(str(quote or ""))
    if not p.is_file() or p.suffix.lower() != ".pdf" or not q_norm:
        return None
    try:
        reader = _get_cached_pdf_reader(p)
        total = len(reader.pages)
    except Exception:
        return None

    # Check hint_page first
    def _matches(pg: int) -> bool:
        txt = normalize(get_pdf_page_text(p, pg, max_chars=100_000))
        return f" {q_norm} " in f" {txt} "

    lo, hi = bounds or (1, total)
    lo, hi = max(1, lo), min(total, hi)
    if lo <= hint_page <= hi and _matches(hint_page):
        return hint_page
    for delta in range(1, radius + 1):
        for cand in (hint_page + delta, hint_page - delta):
            if lo <= cand <= hi and _matches(cand):
                return cand
    return None


def _extract_pages_from_pdf(
    path: Path,
    *,
    start_page: int | None = None,
    end_page: int | None = None,
) -> tuple[int, list[tuple[int, str]]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf is required to ingest PDF files") from exc
    reader = PdfReader(str(path))
    total = len(reader.pages)
    lo = max(1, int(start_page or 1))
    hi = min(total, int(end_page or total))
    pages: list[tuple[int, str]] = []
    for idx in range(lo, hi + 1):
        txt = reader.pages[idx - 1].extract_text() or ""
        pages.append((idx, txt))
    return total, pages


def scan_document_structure(path_or_text: str | Path, *, title: str | None = None) -> dict[str, Any]:
    """Fast structural scan of a thick PDF/DOCX/MD file -> chapters with exact body page ranges.

    Handles books that have both a Table of Contents (early pages) and actual chapter starts
    (later pages), picking the body start page while capturing full chapter titles and sample questions.
    """
    p = Path(str(path_or_text))
    is_file = not isinstance(path_or_text, str) or (len(str(path_or_text)) < 260 and "\n" not in str(path_or_text) and p.is_file())
    if not is_file:
        doc = ingest_document(path_or_text, title=title, max_anchors=200)
        chapters = [
            {"number": i + 1, "title": t["section"], "start_page": t["page"], "end_page": t["page"], "sample_topics": []}
            for i, t in enumerate(doc.toc[:20])
        ]
        return {
            "title": doc.title,
            "source_path": "",
            "total_pages": doc.total_pages,
            "chapters": chapters,
            "filename_chapter_hints": [],
        }

    resolved = p.resolve()
    doc_title = title or resolved.stem.replace("_", " ").replace("-", " ").strip()
    suffix = resolved.suffix.lower()

    # Extract chapter hints embedded in filename (e.g., `2023_Ch6_7_8_10_...`)
    hint_nums: list[int] = []
    m_hint = re.search(r"(?:ch|chapter|chuong)[_\-\s]*(\d+(?:[_\-\s]+\d+)*)", resolved.stem, re.IGNORECASE)
    if m_hint:
        hint_nums = [int(x) for x in re.findall(r"\d+", m_hint.group(1))]

    if suffix != ".pdf":
        doc = ingest_document(resolved, title=doc_title, max_anchors=260)
        chapters = [
            {"number": i + 1, "title": t["section"], "start_page": t["page"], "end_page": t["page"], "sample_topics": []}
            for i, t in enumerate(doc.toc[:24])
        ]
        return {
            "title": doc_title,
            "source_path": str(resolved),
            "total_pages": doc.total_pages,
            "chapters": chapters,
            "filename_chapter_hints": hint_nums,
        }

    total_pages, all_pages = _extract_pages_from_pdf(resolved)
    # Track occurrences of CHAPTER N across pages (TOC vs Body)
    toc_titles: dict[int, str] = {}
    body_starts: dict[int, tuple[int, str, list[str]]] = {}
    toc_topics: dict[int, list[str]] = {}
    active_toc_ch: int | None = None

    for page_no, txt in all_pages:
        lines = [ln.strip() for ln in txt.replace("\r\n", "\n").splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            m = _CHAPTER_RE.match(ln)
            if m:
                ch_num = int(m.group(1))
                rest = m.group(2).strip()
                # If title wrapped to next line (common in PDFs), stitch short uppercase continuation
                if (not rest or len(rest) < 28) and i + 1 < len(lines):
                    nxt = lines[i + 1]
                    if len(nxt) <= 50 and not _CHAPTER_RE.match(nxt) and "?" not in nxt:
                        rest = (rest + " " + nxt).strip()
                ch_title = rest or f"Chapter {ch_num}"
                is_early_toc = page_no <= max(20, int(total_pages * 0.08)) and (ch_num in toc_titles or len(lines) > 12)
                if ch_num not in toc_titles and page_no <= max(22, int(total_pages * 0.09)):
                    toc_titles[ch_num] = ch_title
                    active_toc_ch = ch_num
                elif not is_early_toc or ch_num in toc_titles:
                    if ch_num not in body_starts:
                        # Prefer the richer title from TOC if body title was truncated
                        best_title = toc_titles.get(ch_num, ch_title)
                        if len(ch_title) > len(best_title):
                            best_title = ch_title
                        body_starts[ch_num] = (page_no, best_title, [])
                continue

            # Collect sample question lines while scanning TOC pages
            if active_toc_ch is not None and page_no <= max(22, int(total_pages * 0.09)):
                if "?" in ln and 14 <= len(ln) <= 115:
                    lst = toc_topics.setdefault(active_toc_ch, [])
                    if len(lst) < 8:
                        lst.append(ln)

    # Merge TOC & Body starts into clean chapter ranges
    ordered_nums = sorted(set(body_starts.keys()) | set(toc_titles.keys()))
    chapters_out: list[dict[str, Any]] = []
    for idx, num in enumerate(ordered_nums):
        if num in body_starts:
            start_pg, ch_title, _ = body_starts[num]
        else:
            start_pg = 1
            ch_title = toc_titles.get(num, f"Chapter {num}")
        next_start = total_pages + 1
        for nxt_num in ordered_nums[idx + 1 :]:
            if nxt_num in body_starts and body_starts[nxt_num][0] >= start_pg:
                next_start = body_starts[nxt_num][0]
                break
        end_pg = max(start_pg, next_start - 1)
        chapters_out.append(
            {
                "number": num,
                "title": ch_title,
                "start_page": start_pg,
                "end_page": end_pg,
                "page_count": end_pg - start_pg + 1,
                "sample_topics": toc_topics.get(num, [])[:6],
            }
        )

    return {
        "title": doc_title,
        "source_path": str(resolved),
        "total_pages": total_pages,
        "chapters": chapters_out,
        "filename_chapter_hints": hint_nums,
    }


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


def ingest_document(
    path_or_text: str | Path,
    *,
    title: str | None = None,
    max_anchors: int = 260,
    start_page: int | None = None,
    end_page: int | None = None,
) -> IngestedDocument:
    """Ingest a file (.md, .txt, .pdf, .docx) or raw markdown text into line-level DocAnchors."""
    source_path = ""
    doc_title = title or "Tài liệu học tập"
    pages: list[tuple[int, str]] = []
    total_pages = 1

    p = Path(str(path_or_text))
    if not isinstance(path_or_text, str) or (len(str(path_or_text)) < 260 and "\n" not in str(path_or_text) and p.is_file()):
        resolved = p.resolve()
        source_path = str(resolved)
        doc_title = title or resolved.stem.replace("_", " ").replace("-", " ").strip()
        suffix = resolved.suffix.lower()
        if suffix == ".pdf":
            total_pages, pages = _extract_pages_from_pdf(resolved, start_page=start_page, end_page=end_page)
        elif suffix == ".docx":
            pages = _extract_pages_from_docx(resolved)
            total_pages = len(pages)
        else:
            pages = [(1, resolved.read_text(encoding="utf-8", errors="replace"))]
            total_pages = 1
    else:
        pages = [(1, str(path_or_text))]
        total_pages = 1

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
        total_pages=max(1, total_pages),
        anchors=anchors,
        toc=toc[:40],
    )
