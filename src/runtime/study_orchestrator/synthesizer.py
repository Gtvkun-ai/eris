# -*- coding: utf-8 -*-
"""Multi-Source Fetcher & 2-Pass Dialectical Synthesizer for Eris Study Orchestrator.

Reads multiple heterogeneous sources (open URLs, local PDF/DOCX/MD/TXT files, or pasted notes),
honestly labels each source's verification status (`full_text`, `abstract_only`, `blocked`),
and runs a 2-pass synthesis (Extract -> Synthesize) via Gemini Worker (with deterministic offline fallback)
to produce a grounded, citation-linked Markdown report loaded straight into the Study Board.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

import requests

from .blackboard import StudyBlackboard
from .doc_ingestor import IngestedDocument, ingest_document

_PAYWALL_CUES = (
    "subscribe to read",
    "sign in to access",
    "purchase pdf",
    "institutional access",
    "buy this article",
    "access through your institution",
    "enable javascript and cookies",
    "just a moment...",
)


@dataclass
class SourceItem:
    index: int
    title: str
    source_ref: str
    kind: str  # url | file | note
    status: str  # full_text | abstract_only | blocked | error
    text: str
    warning: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _CleanHTMLTextParser(HTMLParser):
    """Lightweight stdlib HTML -> clean text + title + meta description extractor."""

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.meta_desc = ""
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg", "nav", "footer", "header"}:
            self._skip_depth += 1
            return
        if t == "title":
            self._in_title = True
        elif t == "meta":
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            if attr_map.get("name", "").lower() in {"description", "dc.description"} or attr_map.get("property", "").lower() == "og:description":
                if not self.meta_desc and attr_map.get("content"):
                    self.meta_desc = attr_map["content"].strip()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg", "nav", "footer", "header"}:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif t == "title":
            self._in_title = False
        elif t in {"p", "h1", "h2", "h3", "h4", "li", "article", "section", "br", "div"} and self._skip_depth == 0:
            self.chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        elif self._skip_depth == 0:
            cleaned = re.sub(r"\s+", " ", data).strip()
            if cleaned:
                self.chunks.append(cleaned + " ")


def _parse_html(html_text: str) -> tuple[str, str, str]:
    parser = _CleanHTMLTextParser()
    parser.feed(html_text)
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    raw_body = "".join(parser.chunks)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw_body.split("\n")]
    body = "\n".join(ln for ln in lines if len(ln) >= 24)
    return title, parser.meta_desc, body


def fetch_source(
    raw_entry: str | dict[str, Any],
    *,
    index: int,
    http_get: Callable[[str], tuple[int, str]] | None = None,
    timeout_sec: float = 10.0,
) -> SourceItem:
    """Ingest a single URL, local file path, uploaded {name, content}, or pasted note."""
    if isinstance(raw_entry, dict):
        name = str(raw_entry.get("name") or f"Tài liệu {index}")
        content = str(raw_entry.get("content") or "").strip()
        if content:
            return SourceItem(
                index=index,
                title=name,
                source_ref=name,
                kind="file",
                status="full_text",
                text=content[:14000],
            )
        raw_entry = str(raw_entry.get("source") or raw_entry.get("url") or raw_entry.get("path") or "")

    item = str(raw_entry or "").strip()
    if not item:
        return SourceItem(index=index, title=f"Nguồn {index}", source_ref="", kind="note", status="error", text="", warning="Nguồn rỗng.")

    # 1. URL source
    if re.match(r"^https?://", item, re.IGNORECASE):
        url = item.split()[0].strip()
        try:
            if http_get is not None:
                status_code, html_body = http_get(url)
            else:
                resp = requests.get(
                    url,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; ErisStudyBot/1.0)"},
                    timeout=timeout_sec,
                )
                status_code, html_body = resp.status_code, resp.text
        except Exception as exc:
            return SourceItem(
                index=index,
                title=url,
                source_ref=url,
                kind="url",
                status="error",
                text="",
                warning=f"Không truy cập được URL ({type(exc).__name__}).",
            )

        if status_code in {401, 403, 429} or status_code >= 400:
            return SourceItem(
                index=index,
                title=url,
                source_ref=url,
                kind="url",
                status="blocked",
                text="",
                warning=f"Trang chặn truy cập tự động hoặc yêu cầu đăng nhập (HTTP {status_code}). Cần kiểm tra trực tiếp hoặc tải PDF.",
            )

        title, meta_desc, body = _parse_html(html_body)
        lower_all = (title + " " + body[:1500]).lower()
        paywalled = any(cue in lower_all for cue in _PAYWALL_CUES)
        if paywalled or len(body) < 350:
            usable = (meta_desc + "\n" + body).strip()[:2500]
            return SourceItem(
                index=index,
                title=title or url,
                source_ref=url,
                kind="url",
                status="abstract_only" if usable else "blocked",
                text=usable,
                warning="Chỉ trích được phần tóm tắt / metadata (trang có thể giới hạn paywall hoặc render JS). Nên kiểm chứng trước khi trích dẫn sâu.",
            )
        return SourceItem(
            index=index,
            title=title or url,
            source_ref=url,
            kind="url",
            status="full_text",
            text=body[:14000],
        )

    # 2. Local file path
    if "\n" not in item and len(item) < 260:
        p = Path(item.strip('"').strip("'"))
        if p.is_file():
            try:
                doc = ingest_document(p, max_anchors=200)
                joined = "\n".join(a.text for a in doc.anchors)
                return SourceItem(
                    index=index,
                    title=doc.title,
                    source_ref=str(p.resolve()),
                    kind="file",
                    status="full_text",
                    text=joined[:14000],
                )
            except Exception as exc:
                return SourceItem(
                    index=index,
                    title=p.name,
                    source_ref=str(p),
                    kind="file",
                    status="error",
                    text="",
                    warning=f"Lỗi đọc file: {exc}",
                )

    # 3. Pasted note / excerpt
    first_line = item.splitlines()[0].strip()[:80]
    return SourceItem(
        index=index,
        title=first_line or f"Ghi chú {index}",
        source_ref="Ghi chú người dùng",
        kind="note",
        status="full_text",
        text=item[:14000],
    )


def split_raw_sources(raw_text: str) -> list[str]:
    """Split a pasted multi-source block into individual URLs, file paths, or note blocks."""
    text = str(raw_text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    if "\n---\n" in text:
        return [blk.strip() for blk in text.split("\n---\n") if blk.strip()]
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    # If most lines look like URLs or file paths, treat each line as a separate source
    url_or_path = sum(1 for ln in lines if re.match(r"^https?://", ln, re.I) or Path(ln.strip('"')).suffix.lower() in {".pdf", ".docx", ".md", ".txt"})
    if url_or_path >= max(1, len(lines) // 2):
        return lines
    return [text]


class MultiSourceSynthesizer:
    def __init__(
        self,
        blackboard: StudyBlackboard,
        *,
        gemini_url: str | None = None,
        gemini_model: str | None = None,
        llm_caller: Callable[[str], str] | None = None,
        http_get: Callable[[str], tuple[int, str]] | None = None,
        timeout_sec: float = 24.0,
    ) -> None:
        self.bb = blackboard
        self.gemini_url = (gemini_url or os.getenv("ERIS_GEMINI_DOCKER_URL") or "http://127.0.0.1:8000/v1").rstrip("/")
        self.gemini_model = (gemini_model or os.getenv("ERIS_GEMINI_TOOL_MODEL") or "gemini-4-hydrogen").strip()
        self._llm_caller = llm_caller
        self._http_get = http_get
        self.timeout_sec = max(5.0, float(timeout_sec))

    def _call_llm(self, prompt: str) -> str | None:
        if self._llm_caller is not None:
            try:
                return str(self._llm_caller(prompt) or "")
            except Exception:
                return None
        try:
            resp = requests.post(
                f"{self.gemini_url}/chat/completions",
                json={
                    "model": self.gemini_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                },
                timeout=self.timeout_sec,
            )
            if resp.status_code >= 400:
                return None
            return str(resp.json()["choices"][0]["message"]["content"] or "")
        except Exception:
            return None

    def _pass1_extract(self, src: SourceItem, *, use_llm: bool) -> dict[str, Any]:
        if src.status in {"blocked", "error"} or not src.text.strip():
            return {
                "index": src.index,
                "title": src.title,
                "status": src.status,
                "claim": "Chưa trích được nội dung đầy đủ.",
                "evidence": "",
                "caveat": src.warning or "Cần kiểm chứng trực tiếp nguồn gốc.",
            }
        if use_llm:
            prompt = (
                "Trích xuất ngắn gọn nội dung nguồn sau thành JSON duy nhất:\n"
                '{"claim":"luận điểm cốt lõi 1-2 câu","evidence":"số liệu/bằng chứng cụ thể nếu có","caveat":"giới hạn hoặc điều cần lưu ý"}\n\n'
                f"Nguồn [{src.index}] ({src.status}): {src.title}\n{src.text[:4500]}"
            )
            raw = self._call_llm(prompt) or ""
            m = re.search(r"\{[\s\S]*\}", raw)
            if m:
                try:
                    parsed = json.loads(m.group(0))
                    if isinstance(parsed, dict) and parsed.get("claim"):
                        return {
                            "index": src.index,
                            "title": src.title,
                            "status": src.status,
                            "claim": str(parsed.get("claim", ""))[:320],
                            "evidence": str(parsed.get("evidence", ""))[:260],
                            "caveat": str(parsed.get("caveat") or src.warning)[:220],
                        }
                except json.JSONDecodeError:
                    pass

        # Deterministic offline extraction
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", src.text) if len(s.strip()) >= 28]
        claim = sentences[0][:240] if sentences else src.text[:240]
        evidence = sentences[1][:220] if len(sentences) > 1 else ""
        return {
            "index": src.index,
            "title": src.title,
            "status": src.status,
            "claim": claim,
            "evidence": evidence,
            "caveat": src.warning or ("Chỉ dựa trên phần tóm tắt." if src.status == "abstract_only" else ""),
        }

    def _pass2_synthesize_markdown(
        self,
        *,
        topic: str,
        goal_mode: str,
        sources: list[SourceItem],
        extracts: list[dict[str, Any]],
        use_llm: bool,
    ) -> tuple[str, str]:
        if use_llm:
            extracts_json = json.dumps(extracts, ensure_ascii=False, indent=2)
            prompt = (
                "Bạn là Worker tổng hợp tri thức đa nguồn cho gia sư Eris.\n"
                f"Chủ đề: {topic}\n"
                f"Mục tiêu học: {goal_mode}\n"
                "Từ các thẻ trích xuất dưới đây, hãy viết 1 bài báo cáo nén (Markdown gọn, sắc bén, "
                "dài khoảng 15-25 dòng gạch đầu dòng) để giúp người học THÔNG TƯ TƯỞNG:\n"
                "1. Không liệt kê máy móc từng nguồn; hãy tổng hợp thành trục tư tưởng chính.\n"
                "2. Chỉ rõ điểm đồng thuận và điểm phản biện/đối lập giữa các nguồn, gắn mã [1], [2]...\n"
                "3. Trung thực ghi cảnh báo với mọi nguồn có status là abstract_only hoặc blocked.\n"
                "4. Dùng các heading Markdown: `## 1. Trục tư tưởng cốt lõi`, `## 2. Góc nhìn đối lập & Bằng chứng`, "
                "`## 3. Kết luận hành động`, `## 4. Danh mục nguồn & Độ tin cậy`.\n\n"
                f"Dữ liệu các nguồn:\n{extracts_json}"
            )
            generated = (self._call_llm(prompt) or "").strip()
            if generated and len(generated) >= 180:
                if not generated.startswith("#"):
                    generated = f"# Báo cáo tổng hợp: {topic}\n\n" + generated
                return generated, "gemini"

        # Deterministic offline synthesis report
        lines = [
            f"# Báo cáo tổng hợp: {topic}",
            "",
            "## 1. Trục tư tưởng cốt lõi",
        ]
        usable = [e for e in extracts if e["status"] in {"full_text", "abstract_only"}]
        if usable:
            for e in usable[:4]:
                lines.append(f"- [{e['index']}] **{e['title']}**: {e['claim']}")
        else:
            lines.append("- Chưa đọc được nội dung mở từ các nguồn đã nạp — cần bổ sung file PDF hoặc ghi chú trực tiếp.")

        lines.extend(["", "## 2. Bằng chứng & Điểm cần đối chiếu"])
        evidences = [e for e in usable if e.get("evidence")]
        if evidences:
            for e in evidences[:4]:
                lines.append(f"- Bằng chứng từ [{e['index']}]: {e['evidence']}")
        else:
            lines.append("- Các nguồn hiện tại chủ yếu nêu luận điểm tổng quan; hãy đối chiếu thêm số liệu thực nghiệm khi thảo luận với Eris.")

        lines.extend(
            [
                "",
                "## 3. Kết luận hành động",
                "- Quy tắc cốt lõi: Tự phân tích vấn đề trước, chỉ dùng AI để phản biện và kiểm chứng lập luận thay vì giao phó hoàn toàn.",
                "- Khi học cùng Eris: Bấm 'Đã đọc' từng dòng sáng và thử tự bảo vệ quan điểm của bạn ở ô Ép ráp tay.",
                "",
                "## 4. Danh mục nguồn & Độ tin cậy",
            ]
        )
        for src in sources:
            warn = f" — Lưu ý: {src.warning}" if src.warning else ""
            lines.append(f"- [{src.index}] {src.title} (`{src.status}`){warn} · {src.source_ref}")
        return "\n".join(lines) + "\n", "deterministic"

    def synthesize_into_blackboard(
        self,
        *,
        topic: str,
        raw_sources: list[str | dict[str, Any]],
        goal_mode: str = "deep_mastery",
        use_llm: bool = True,
    ) -> dict[str, Any]:
        self.bb.set_worker_status("fetching_sources")
        sources: list[SourceItem] = []
        for idx, entry in enumerate(raw_sources[:12], start=1):
            sources.append(fetch_source(entry, index=idx, http_get=self._http_get))

        self.bb.set_worker_status("synthesizing")
        extracts = [self._pass1_extract(src, use_llm=use_llm) for src in sources]
        report_md, engine = self._pass2_synthesize_markdown(
            topic=topic or "Tổng hợp đa nguồn",
            goal_mode=goal_mode,
            sources=sources,
            extracts=extracts,
            use_llm=use_llm,
        )

        doc: IngestedDocument = ingest_document(report_md, title=f"Tổng hợp: {topic or 'Đa nguồn'}")
        self.bb.load_document(doc, goal_mode=goal_mode)

        # Populate live notes with source verification summary & key caveats
        full_cnt = sum(1 for s in sources if s.status == "full_text")
        abs_cnt = sum(1 for s in sources if s.status == "abstract_only")
        blk_cnt = sum(1 for s in sources if s.status in {"blocked", "error"})
        self.bb.patch_live_note(
            title=f"Kiểm chứng nguồn ({len(sources)} nguồn)",
            content=f"Đọc đầy đủ: {full_cnt} · Chỉ tóm tắt: {abs_cnt} · Bị chặn/lỗi: {blk_cnt} · Engine: {engine}",
            tag="summary",
        )
        for src in sources:
            if src.warning:
                self.bb.patch_live_note(
                    title=f"Cảnh báo nguồn [{src.index}]",
                    content=f"{src.title}: {src.warning}",
                    tag="trap",
                )

        self.bb.set_drill(
            question=(
                f"Sau khi lướt báo cáo tổng hợp về '{topic}', theo bạn luận điểm nào thuyết phục nhất "
                "và có điểm nào giữa các nguồn khiến bạn thấy mâu thuẫn không?"
            ),
            rubric=[
                "Nêu được quan điểm cá nhân rõ ràng",
                "Dẫn chứng được ít nhất 1 nguồn [1]..[n]",
                "Chỉ ra giới hạn hoặc góc nhìn phản biện",
            ],
            hint="Thử đối chiếu 2 nguồn có góc nhìn khác nhau và tự bảo vệ lựa chọn của mình.",
            activate_step=False,
        )
        self.bb.set_worker_status("ready")
        return {
            "ok": True,
            "topic": topic,
            "engine": engine,
            "source_count": len(sources),
            "anchor_count": len(doc.anchors),
            "sources": [s.to_dict() for s in sources],
        }
