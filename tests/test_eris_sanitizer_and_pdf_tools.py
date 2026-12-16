# -*- coding: utf-8 -*-
"""Regression tests for DeepSeek search-banner JSON/bubble sanitizer and file:/// + PDF tools."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pypdf import PdfWriter

from runtime.capabilities.agent_tools import AgentToolsCapability
from runtime.eris_core import ErisCleanRuntime


def test_extract_json_handles_deepseek_search_banner() -> None:
    raw_plain = (
        '搜索到 18 个网页{"kind":"move","say":"Tôi đọc được rồi.",'
        '"speech_ja":"読めたよ。","delivery":"warm","after":"wait_user"}'
    )
    parsed = ErisCleanRuntime._extract_json(raw_plain)
    assert parsed is not None
    assert parsed["kind"] == "move"
    assert parsed["speech_ja"] == "読めたよ。"

    raw_fenced = (
        "已搜索到 6 个网页\n```json\n"
        '{"kind":"delegate_tools","task":"Đọc file PDF Java"}\n'
        "```"
    )
    parsed2 = ErisCleanRuntime._extract_json(raw_fenced)
    assert parsed2 is not None
    assert parsed2["kind"] == "delegate_tools"

    # Plain prose with unrelated braces must NOT be misparsed as an action JSON.
    assert ErisCleanRuntime._extract_json("搜索到 5 个网页Đây là {ví dụ} không phải JSON.") is None


def test_clean_bubble_text_strips_banner_citations_and_preserves_bold() -> None:
    dirty = (
        "搜索到 18 个网页Tôi biết cuốn sách này. "
        "**Interview Guide** của Ajay Rathod[18](https://www.cdn.amazon.co.jp/stores/Ajay-Rathod?a=1#1). "
        "- **Ch6**: Java 8 *cười nhẹ* tách *dependency* ra khỏi *object* "
        "- **Ch8**: Spring Boot[15](https://techbelievers.com/store/java#1)."
    )
    cleaned = ErisCleanRuntime._clean_bubble_text(dirty)
    assert "搜索到" not in cleaned
    assert "http" not in cleaned
    assert "* *" not in cleaned
    assert "*cười nhẹ*" not in cleaned
    assert "cười nhẹ" not in cleaned
    assert "tách dependency ra khỏi object" in cleaned
    assert "Interview Guide của Ajay Rathod." in cleaned
    assert "Ch6: Java 8" in cleaned
    assert "Ch8: Spring Boot." in cleaned


def _make_sample_pdf(path: Path) -> None:
    """Create a valid 2-page PDF with real extractable text."""
    # Build minimal valid PDF with standard Type1 Helvetica font so pypdf extracts text reliably.
    stream1 = b"BT /F1 12 Tf 50 700 Td (Chapter 6: Java 8 Lambda and Stream API) Tj ET"
    stream2 = b"BT /F1 12 Tf 50 700 Td (Chapter 8: Spring Framework IoC and Dependency Injection) Tj ET"
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 7 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 7 0 R >> >> /Contents 6 0 R >> endobj\n",
        b"5 0 obj << /Length " + str(len(stream1)).encode() + b" >> stream\n" + stream1 + b"\nendstream endobj\n",
        b"6 0 obj << /Length " + str(len(stream2)).encode() + b" >> stream\n" + stream2 + b"\nendstream endobj\n",
        b"7 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode())
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode())
    buf.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    path.write_bytes(bytes(buf))
    # Sanity check PdfWriter import works as well
    assert PdfWriter is not None


def test_file_uri_pdf_read_and_search(tmp_path: Path) -> None:
    pdf_path = tmp_path / "2023_Ch6_7_8_10_Interview_Guide To Clear Java.pdf"
    _make_sample_pdf(pdf_path)

    cap = AgentToolsCapability(workspace_root=tmp_path, enable_mcp=False, enable_ui_confirm=False)
    try:
        # 1. Read PDF via file:/// URI with %20 URL-encoding
        uri = "file:///" + str(pdf_path).replace("\\", "/").replace(" ", "%20")
        res = cap.invoke_for_root(
            arguments={"tool": "read_file", "args": {"path": uri, "start_line": 1, "max_lines": 50}},
            event=None,
            recent_history=(),
        )
        assert res["status"] == "ok"
        assert "2 pages" in res["output"]
        assert "Java 8 Lambda and Stream API" in res["output"]
        assert "Spring Framework IoC" in res["output"]

        # 2. Search inside the single PDF file via file:/// URI
        s_pdf = cap.invoke_for_root(
            arguments={"tool": "search_files", "args": {"query": "Spring Framework", "path": uri}},
            event=None,
            recent_history=(),
        )
        assert s_pdf["status"] == "ok"
        assert ":p2:" in s_pdf["output"]
        assert "Dependency Injection" in s_pdf["output"]

        # 3. Search directory with space instead of underscore ("Interview Guide" -> Interview_Guide)
        s_dir = cap.invoke_for_root(
            arguments={"tool": "search_files", "args": {"query": "Interview Guide", "path": str(tmp_path)}},
            event=None,
            recent_history=(),
        )
        assert s_dir["status"] == "ok"
        assert "[FILE]" in s_dir["output"]
        assert "Interview_Guide To Clear Java.pdf" in s_dir["output"]

        # 4. Direct PDF page jump (page=2) + fuzzy underscore/space filename recovery
        typo_path = str(tmp_path / "2023_Ch6_7_8_10_Interview_Guide_To_Clear_Java.pdf")
        p2 = cap.invoke_for_root(
            arguments={"tool": "read_file", "args": {"path": typo_path, "page": 2}},
            event=None,
            recent_history=(),
        )
        assert p2["status"] == "ok"
        assert "showing pages 2-2" in p2["output"]
        assert "Spring Framework IoC" in p2["output"]
        assert "Java 8 Lambda" not in p2["output"]
    finally:
        cap.close()


def test_delegate_tools_preamble_and_progress_yapping(tmp_path: Path, monkeypatch) -> None:
    import json

    monkeypatch.setenv("ERIS_HOME", str(tmp_path / "home"))
    pdf_path = tmp_path / "demo_java.pdf"
    _make_sample_pdf(pdf_path)

    llm_calls: list[list[dict]] = []

    def fake_llm(messages: list[dict]) -> str:
        llm_calls.append(messages)
        if len(llm_calls) == 1:
            return json.dumps(
                {
                    "kind": "delegate_tools",
                    "task": f"Tìm và đọc trang Spring Framework trong {pdf_path}",
                    "preamble": "Đợi tôi xíu, để tôi lật xem mục Spring nằm trang nào đã…",
                    "preamble_ja": "ちょっと待ってね、Springのページ探してみるよ…",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "kind": "move",
                "say": "Rồi, mở trang 2 ra đi — nhìn ngay phần Spring Framework IoC kìa.",
                "speech_ja": "よし、2ページ開いて。Spring FrameworkのIoCのとこ見て。",
                "delivery": "warm",
                "after": "wait_user",
            },
            ensure_ascii=False,
        )

    worker_step = {"n": 0}

    def fake_gemini(messages: list[dict]) -> str:
        worker_step["n"] += 1
        if worker_step["n"] == 1:
            return json.dumps({"tool": "search_files", "args": {"query": "Spring", "path": str(pdf_path)}})
        return json.dumps({"done": True, "facts": "Trang 2 có Chapter 8: Spring Framework IoC and Dependency Injection."})

    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=fake_llm,
    )
    rt.gemini_worker._caller = fake_gemini
    sent_udp: list[tuple[tuple[str, int], dict]] = []
    rt.send_udp = lambda addr, payload: sent_udp.append((addr, dict(payload)))  # type: ignore[method-assign]

    res = rt.process_chat_turn(f"giảng Spring trong {pdf_path}")
    rt._stop.set()

    # Preamble was emitted as an interim bubble AND recorded in yapped
    assert res["yapped"] == ["Đợi tôi xíu, để tôi lật xem mục Spring nằm trang nào đã…"]
    godot_texts = [p["text"] for addr, p in sent_udp if addr == rt.godot_addr and "text" in p]
    assert len(godot_texts) == 2
    assert "Đợi tôi xíu" in godot_texts[0]
    assert "mở trang 2 ra đi" in godot_texts[1]

    # Worker progress updated Live2D status label with exact page hit
    live2d_labels = [
        p.get("status_label", "")
        for addr, p in sent_udp
        if addr == rt.live2d_addr and p.get("type") == "thinking_started"
    ]
    assert any("trang 2" in lbl for lbl in live2d_labels)

    # Final LLM turn received the already-yapped note so it continues smoothly without repeating
    assert len(llm_calls) == 2
    assert "BẠN ĐÃ NÓI CHÊM TRONG LÚC DÒ" in str(llm_calls[1][-1]["content"])

    # Active study notes persist on the desk for follow-up / continue_self turns without re-calling worker
    assert rt._active_study_notes is not None
    assert "Spring Framework IoC" in rt._active_study_notes["facts"]
    followup_sys = rt._build_system_prompt("giảng tiếp câu sau đi")
    assert "TÀI LIỆU / TRANG ĐANG MỞ SẴN TRÊN BÀN" in followup_sys
    assert "Spring Framework IoC" in followup_sys


def test_continue_self_prefetches_early_and_queues_without_interrupt(tmp_path: Path, monkeypatch) -> None:
    import json

    monkeypatch.setenv("ERIS_HOME", str(tmp_path / "home"))
    calls = {"n": 0}

    def fake_llm(_messages: list[dict]) -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            return json.dumps(
                {
                    "kind": "move",
                    "say": "Mở trang 173 ra đi, nhìn ngay câu đầu nè.",
                    "speech_ja": "173ページ開いて、最初の質問見て。",
                    "delivery": "curious",
                    "after": "continue_self",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "kind": "move",
                "say": "DI nghĩa là tách việc tạo dependency ra ngoài class.",
                "speech_ja": "DIは依存オブジェクトの生成を外に出すことだよ。",
                "delivery": "warm",
                "after": "wait_user",
            },
            ensure_ascii=False,
        )

    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        enable_tts=True,
        enable_ui_confirm=False,
        llm_caller=fake_llm,
    )
    scheduled: list[tuple[str, float, int]] = []
    rt._schedule_continuation = lambda *, after_mode, delay_sec, depth: scheduled.append((after_mode, delay_sec, depth))  # type: ignore[method-assign]
    voice_calls: list[dict] = []

    def fake_speak_async(text, *, turn_id, emotion="calm", language="ja", on_audio_ready=None, interrupt=True):
        voice_calls.append({"text": text, "interrupt": interrupt})
        if callable(on_audio_ready):
            on_audio_ready(12000.0)  # 12s audio

    rt.voice.speak_async = fake_speak_async  # type: ignore[method-assign]

    rt.process_chat_turn("giảng trang 173 đi")
    # Even for 12s audio, continue_self schedules early at 1.5s to prefetch beat 2 while beat 1 plays!
    assert scheduled == [("continue_self", 1.5, 0)]
    assert voice_calls[0]["interrupt"] is True

    # Beat 2 (continuation_depth=1) queues with interrupt=False so it never cuts off beat 1
    rt.process_chat_turn("[CONTINUATION_DUE] nối tiếp", proactive=True, continuation_depth=1, expected_gen=rt._continuation_gen)
    assert len(voice_calls) == 2
    assert voice_calls[1]["interrupt"] is False
    rt._stop.set()


