"""Offline regressions for Desk page selection, PDF receipts and the actual voice prompt."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from runtime.eris_core import ErisCleanRuntime  # noqa: E402
from tools.interactive_stage import server  # noqa: E402


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "WORKSPACE_ROOT", tmp_path)
    monkeypatch.setenv("ERIS_STAGE_OFFLINE_WORKER", "1")
    monkeypatch.setenv("ERIS_STAGE_NO_WAKEUP", "1")
    pdf = tmp_path / "spring.pdf"
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    for n in range(1, 199):
        page = writer.add_blank_page(width=612, height=792)
        text = {
            173: "What is Dependency Injection?",
            174: "Setter injection: the IoC framework uses a separate container.",
            175: "Which type of injection?",
            176: "How does an IoC container work?",
        }.get(n)
        if text:
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET".encode())
            page[NameObject("/Contents")] = writer._add_object(stream)
            page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
    writer.write(str(pdf))
    hub = server.StageHub(auto_launch=False)
    hub.blackboard.set_pdf_view(
        path=str(pdf), page=173, total_pages=198,
        chapters=[dict(number=6, title="Spring", start_page=173, end_page=198)],
    )
    return hub


def call(desk, name, **args):
    return json.loads(server.dispatch_tool_call(desk, name, args))


def test_navigation_scout_and_stale_receipt(desk):
    bb = desk.blackboard
    assert call(desk, "study_brief")["user_viewing"]["page"] == 173
    bb.update_user_viewing(page=173, selected_text="Dependency")
    old_id = bb.snapshot()["pdf_view"]["render_id"]
    call(desk, "desk_open_pdf", page=174)
    assert not bb.update_user_viewing(page=173, render_id=old_id, rendered=True)
    view = call(desk, "study_brief")["user_viewing"]
    assert view["page"] == 174 and view["page_text"].startswith("Setter injection")
    assert not view["selected_text"]
    scout = desk.bg_manager.run_scout_sync(scope="", use_llm=False)
    assert (scout["start_page"], scout["end_page"]) == (173, 198)
    result = call(desk, "desk_highlight", page=174, quote="IoC Container")
    assert result["page"] == 176 and not result["highlighted"]
    assert result["render_status"] == "pending"
    assert call(desk, "study_brief")["user_viewing"]["page"] == 176
    bb.update_user_viewing(page=175, render_id=bb.snapshot()["pdf_view"]["render_id"], rendered=True)
    assert not bb.snapshot()["pdf_view"]["highlight_quote"]
    assert call(desk, "study_brief")["user_viewing"]["page"] == 175


@pytest.mark.parametrize("name", ["desk_open_pdf", "desk_highlight"])
def test_missing_quote_does_not_move_desk(desk, name):
    before = desk.blackboard.snapshot()["pdf_view"]
    result = call(desk, name, page=174, quote="Missing quote")
    assert not result["ok"] and result["error"] == "quote_not_found"
    assert desk.blackboard.snapshot()["pdf_view"] == before


def connect(rt, desk):
    for name in ("study_brief", "desk_open_pdf", "desk_highlight"):
        rt.agent_tools_capability.registry.register(
            name="mcp_eris_stage_" + name, parameters={}, description=name,
            handler=lambda _name=name, **kw: server.dispatch_tool_call(desk, _name, kw),
        )


def test_prompt_keeps_scout_and_page_evidence(desk, tmp_path):
    bb = desk.blackboard
    bb.set_pdf_view(page=174)
    bb.set_skeleton(scope="Ch.6", start_page=173, end_page=198, angle="",
                    stops=[{"page": 173 + i, "title": "T" * 55, "gist": "ế" * 90} for i in range(5)])
    bb.update_learning_contract(purpose="học" * 100, prior_level="từ đầu")
    for _ in range(3):
        bb.push_ready_inbox("note", "dữ liệu " * 100)
    rt = ErisCleanRuntime(workspace_root=tmp_path, enable_tts=False, enable_ui_confirm=False)
    try:
        connect(rt, desk)
        prompt = rt._build_system_prompt("Tôi thấy Setter injection")
        raw = prompt.split("[ERIS STUDY BOARD & BACKGROUND WORKER]\n")[1].split("\n\n")[0]
        assert len(raw.encode()) <= 5900
        brief = json.loads(raw)
        assert brief["user_viewing"]["page_text"].startswith("Setter injection")
        assert len(brief["active_skeleton"]["stops"]) == 5
        assert brief["directive"]
    finally:
        rt._stop.set()


def test_unconfirmed_highlight_never_becomes_spoken_success(desk, tmp_path, monkeypatch):
    rt = ErisCleanRuntime(workspace_root=tmp_path, enable_tts=False, enable_ui_confirm=False)
    try:
        connect(rt, desk)
        rt._study_session_active = True
        # Simulate an absent browser without paying the two-second timeout.
        monkeypatch.setattr(desk.blackboard, "wait_for_render",
                            lambda *args: desk.blackboard.snapshot()["pdf_view"])
        vi, ja = rt._prepare_pdf_speech([], 'Đây, tôi quét sáng luôn chỗ "IoC Container"', "成功")
        assert "176" in vi and "đang chờ" in vi and "成功" not in ja
        vi, ja = rt._prepare_pdf_speech([{"op": "highlight", "quote": "Missing"}], "đã tô sáng", "成功")
        assert "chưa tìm thấy" in vi and "成功" not in ja
    finally:
        rt._stop.set()


@pytest.mark.parametrize("marked", [True, False])
def test_pdf_receipt_precedes_history_and_audio(desk, tmp_path, monkeypatch, marked):
    def answer(messages):
        return json.dumps(dict(kind="move", say="Đã tô trang 174", speech_ja="174ページ",
                               stage_cues=[dict(op="highlight", quote="IoC Container", page=174)]))

    def acknowledge(**kwargs):
        pv = desk.blackboard.snapshot()["pdf_view"]
        desk.blackboard.update_user_viewing(page=pv["page"], render_id=pv["render_id"],
                                            rendered=True, highlighted=marked)

    monkeypatch.setattr(desk, "open_study_board", acknowledge)
    monkeypatch.setenv("ERIS_TTS_LANG", "ja")
    rt = ErisCleanRuntime(workspace_root=tmp_path, enable_tts=True, enable_ui_confirm=False, llm_caller=answer)
    try:
        connect(rt, desk)
        spoken = []
        monkeypatch.setattr(rt, "send_udp", lambda *args, **kwargs: None)
        monkeypatch.setattr(rt.voice, "speak_async", lambda words, **kwargs: spoken.append(words))
        result = rt.process_chat_turn("bôi sáng giúp tôi")
        assert rt._history[-1]["content"] == result["say"]
        assert "176" in result["say"] and "174" not in result["say"]
        assert ("đã tô sáng" in result["say"]) == marked
        assert len(spoken) == 1 and "176" in spoken[0] and "174" not in spoken[0]
    finally:
        rt._stop.set()
