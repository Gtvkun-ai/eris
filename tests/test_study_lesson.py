"""Offline end-to-end tests using the generated Spring PDF and the real Stage handlers."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import test_study_pdf_sync as sync
from test_study_pdf_sync import call, connect

from runtime.eris_core import ErisCleanRuntime
from runtime.study_orchestrator.lesson import LESSON_TOOL, prepare_request
from runtime.study_orchestrator.study_context import StudyContext
from tools.interactive_stage import server


pdf_desk = sync.desk


@pytest.fixture
def stage(request, monkeypatch):
    pdf_desk = request.getfixturevalue("pdf_desk")

    def rendered(**kwargs):
        pv = pdf_desk.blackboard.snapshot()["pdf_view"]
        pdf_desk.blackboard.update_user_viewing(
            render_id=pv["render_id"], page=pv["page"], rendered=True, highlighted=bool(pv["highlight_quote"])
        )

    monkeypatch.setattr(pdf_desk, "open_study_board", rendered)
    rendered()
    yield pdf_desk
    for t in pdf_desk.bg_manager._active_threads:
        t.join(5)


def turn(stage, text="", **study):
    token = StudyContext(stage.blackboard.snapshot()).token
    return call(stage, "study_turn", **prepare_request(study, token, text))


def test_semantic_move_one_inference_and_prepared_example(stage, tmp_path, monkeypatch):
    prompts = []

    def answer(messages):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "kind": "move",
                "say": "Xem trang {{page}}.",
                "speech_ja": "{{page}}ページです。",
                "study": {
                    "intent": "show_concept",
                    "concept": "IoC container",
                    "example": {"markdown": "PaymentService nhận gateway từ bên ngoài."},
                },
            }
        )

    rt = ErisCleanRuntime(workspace_root=tmp_path, enable_tts=True, enable_ui_confirm=False, llm_caller=answer)
    try:
        connect(rt, stage)
        rt.agent_tools_capability.registry.register(
            name=LESSON_TOOL,
            parameters={},
            description="lesson",
            handler=lambda **kw: server.dispatch_tool_call(stage, "study_turn", kw),
        )
        audio = []
        monkeypatch.setenv("ERIS_TTS_LANG", "ja")
        monkeypatch.setattr(rt, "send_udp", lambda *a, **kw: None)
        monkeypatch.setattr(rt.voice, "speak_async", lambda text, **kw: audio.append(text))
        res = rt.process_chat_turn("Tìm IoC container cho tôi")
        assert len(prompts) == 1 and "show_concept" in prompts[0]
        assert res["say"] == rt._history[-1]["content"] == "Xem trang 176."
        assert audio == ["176ページです。"]
        snap = stage.blackboard.snapshot()
        assert snap["active_tab"] == "pdf" and "PaymentService" in snap["concept_card"]["markdown"]
        assert snap["pdf_view"]["highlighted"]
        assert call(stage, "study_brief")["lesson"]["current_concept"] == "IoC container"
    finally:
        rt._stop.set()


def test_navigation_review_and_stale_context(stage):
    bb = stage.blackboard
    stale = StudyContext(bb.snapshot()).token
    assert turn(stage, intent="next_page")["page"] == 174
    assert not call(stage, "study_turn", intent="next_page", token=stale)["ok"]
    assert not turn(stage, intent="show_concept", concept="Missing term")["ok"]
    assert bb.snapshot()["pdf_view"]["page"] == 174
    text = "Tôi chưa hiểu setter injection"
    turn(
        stage,
        text,
        intent="discuss",
        concept="Setter injection",
        observations=[dict(concept="Setter injection", kind="confused", evidence=text)],
    )
    assert call(stage, "study_brief")["lesson"]["suggestion"] == "simpler_example"
    assert turn(stage, intent="previous_page")["page"] == 173
    assert turn(stage, intent="review")["page"] == 174
    assert turn(stage, intent="explain", concept="Setter injection", example=dict(markdown="Dùng phương thức setter."))[
        "ok"
    ]
    assert bb.snapshot()["active_tab"] == "concept"


def test_learner_needs_independent_evidence_and_resumes_per_book(stage, tmp_path):
    bb = stage.blackboard
    concept = "Dependency Injection"

    def observe(s, kind, quote=None):
        turn(
            stage,
            s,
            intent="discuss",
            concept=concept,
            observations=[dict(concept=concept, kind=kind, evidence=quote or s, reason="Ví dụ đúng")],
        )
        return bb.snapshot()["learner"][concept.casefold()]["level"]

    turn(
        stage,
        "tôi học từ đầu để thi cuối kỳ",
        contract=dict(purpose="thi cuối kỳ", prior_level="từ đầu", deadline="tuần sau"),
    )
    assert observe("hiểu rồi", "applied") == "seen"
    assert observe("ừ", "applied", "Đây là nội dung do model tự bịa") == "seen"
    s = "Đối tượng nhận phần phụ thuộc từ bên ngoài thay vì tự tạo"
    assert observe(s, "explained") == "explained"
    assert observe(s, "applied") == "explained"
    assert observe("Thay cổng thanh toán bằng cách đổi bean trong cấu hình", "applied") == "verified"
    assert "Đã kiểm chứng" in bb.export_markdown()
    other = tmp_path / "another.pdf"
    shutil.copy(tmp_path / "spring.pdf", other)
    bb.set_pdf_view(path=str(other), page=173)
    assert not bb.snapshot()["learner"] and not bb.snapshot()["learning_contract"]["purpose"]
    fresh = server.StageHub(auto_launch=False).blackboard
    fresh.set_pdf_view(path=str(tmp_path / "spring.pdf"), page=173)
    snap = fresh.snapshot()
    assert snap["learner"][concept.casefold()]["level"] == "verified"
    assert snap["learning_contract"]["purpose"] == "thi cuối kỳ"
    assert not snap["learning_contract"]["deadline"]


def test_one_answer_cannot_count_twice(stage):
    parts = ["Tôi nhận gateway từ constructor của lớp", "Rồi thay dịch vụ thanh toán ở cấu hình"]
    turn(
        stage,
        ". ".join(parts),
        intent="discuss",
        concept="DI",
        observations=[
            dict(concept="DI", kind="explained", evidence=parts[0], reason="Giải thích đúng"),
            dict(concept="di", kind="applied", evidence=parts[1], reason="Áp dụng đúng"),
        ],
    )
    assert stage.blackboard.snapshot()["learner"]["di"]["level"] == "explained"


def test_drill_evaluation_and_reopened_gap(stage):
    bb = stage.blackboard
    turn(stage, intent="practice", concept="DI", question="Nêu ví dụ DI", rubric=["gateway"])
    bb.record_drill_answer("Tôi truyền một gateway qua constructor cho PaymentService")
    bb.record_drill_evaluation(score=1, max_score=1, feedback="Đúng")
    assert bb.snapshot()["learner"]["di"]["level"] == "applied"
    text = "Tôi vẫn chưa hiểu DI"
    turn(stage, text, intent="discuss", observations=[dict(kind="confused", concept="DI", evidence=text)])
    assert bb.snapshot()["learner"]["di"]["level"] == "confused"


def test_review_prefers_where_confusion_happened_over_nearer_occurrence(stage):
    assert turn(stage, intent="next_page")["page"] == 174
    text = "Tôi không hiểu injection"
    turn(
        stage,
        text,
        intent="discuss",
        concept="injection",
        observations=[dict(concept="injection", kind="confused", evidence=text)],
    )
    assert turn(stage, intent="show_concept", concept="IoC container")["page"] == 176
    # Page 175 also says 'injection'. Review must return to 174.
    assert turn(stage, intent="review")["page"] == 174
    turn(stage, intent="previous_page")
    assert turn(stage, intent="resume")["page"] == 174


def test_advance_uses_only_verified_chapter_range(stage):
    stage.blackboard.set_skeleton(
        scope="Ch.6", start_page=173, end_page=198, angle="", stops=[dict(page=176, title="Spring Container")]
    )
    result = turn(stage, intent="continue_lesson")
    assert result["ok"] and result["page"] == 176


def test_worker_does_not_repeat_scout_for_each_turn(stage):
    turn(stage, intent="discuss", concept="DI")
    for thread in stage.bg_manager._active_threads:
        thread.join(5)
    assert stage.blackboard.snapshot()["active_skeleton"]["start_page"] == 173
    turn(stage, intent="discuss", concept="DI")
    inbox = stage.blackboard.snapshot()["ready_inbox"]
    assert len([e for e in inbox if e["kind"] == "skeleton_ready"]) == 1
