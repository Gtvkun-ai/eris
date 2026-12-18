"""One snapshot for the tutor's page, evidence, focus and next steps."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .doc_ingestor import get_pdf_nearby_map, get_pdf_page_text, pdf_page_count


def current_pdf_page(snap: dict[str, Any]) -> int:
    return max(1, int((snap.get("pdf_view") or {}).get("page") or 1))


@dataclass(frozen=True)
class StudyContext:
    snap: dict[str, Any]

    @property
    def pdf(self) -> dict:
        return self.snap.get("pdf_view") or {}

    @property
    def page(self) -> int:
        return current_pdf_page(self.snap)

    @property
    def token(self) -> str:
        return f"{self.snap.get('session_id')}:{self.pdf.get('render_id', '')}:{self.page}"

    @property
    def total(self) -> int:
        return int(self.pdf.get("total_pages") or pdf_page_count(self.pdf.get("path", "")))

    @property
    def chapter(self) -> dict:
        return next(
            (c for c in self.pdf.get("chapters", []) if int(c["start_page"]) <= self.page <= int(c["end_page"])), {}
        )

    @property
    def focus(self) -> str:
        focus = self.snap.get("lesson_focus") or {}
        return focus.get("concept", "") if focus.get("page") == self.page else ""

    @property
    def skeleton(self) -> dict:
        sk = self.snap.get("active_skeleton") or {}
        if sk and sk.get("start_page", 1) <= self.page <= sk.get("end_page", 1):
            return sk
        return {}

    def viewing(self) -> dict:
        pv = self.pdf
        path = pv.get("path", "")
        uv = self.snap.get("user_viewing") or {}
        return {
            "tab": self.snap.get("active_tab", "pdf"),
            "page": self.page,
            "render_status": pv.get("render_status", "unknown"),
            "highlighted": bool(pv.get("highlighted")),
            "highlight_quote": str(pv.get("highlight_quote") or "")[:160],
            "pdf_filename": pv.get("filename", ""),
            "selected_text": str(uv.get("selected_text") or "")[:220] if uv.get("page") == self.page else "",
            "page_text": get_pdf_page_text(path, self.page, max_chars=750) if path else "",
            "nearby_pages": get_pdf_nearby_map(path, self.page, before=1, after=5) if path else [],
        }

    def lesson(self) -> dict:
        ledger = self.snap.get("learner") or {}
        items = sorted(
            ledger.values(),
            key=lambda x: (
                x["concept"].casefold() != self.focus.casefold(),
                x["level"] != "confused",
                -x["events"][-1]["ts"],
            ),
        )
        progress = [
            {
                "concept": x["concept"],
                "level": x["level"],
                "page": x["page"],
                "evidence": x["events"][-1]["evidence"][:100],
            }
            for x in items[:5]
        ]
        stops = [s for s in self.skeleton.get("stops", []) if s["page"] > self.page]
        level = ledger.get(self.focus.casefold(), {}).get("level", "seen")
        suggestion = {
            "confused": "simpler_example",
            "explained": "ask_transfer",
            "applied": "check_new_case",
            "verified": "advance",
        }.get(level, "explain_then_ask")
        return {
            "token": self.token,
            "current_concept": self.focus,
            "learner": progress,
            "resume": self.snap.get("lesson_focus") or None,
            "suggestion": suggestion,
            "next_concepts": [dict(concept=s["title"][:70], page=s["page"]) for s in stops[:3]],
            "pending_action": "render" if self.pdf.get("render_status") == "pending" else None,
        }
