# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from runtime.agent_tools.mcp_client import MCPStdioServer
from runtime.study_orchestrator import (
    StudyBlackboard,
    StudyConductor,
    StudyWorkerPipeline,
    ingest_document,
)


def _http_post(url: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        return json.loads(resp.read().decode("utf-8"))


def test_study_orchestrator_three_loops_and_epoch_guard(tmp_path: Path) -> None:
    doc = ingest_document(ROOT / "data" / "study_samples" / "pldc_sample.md")
    assert len(doc.anchors) >= 10
    assert len(doc.toc) >= 3

    bb = StudyBlackboard(session_id="test_pldc", storage_dir=tmp_path)
    conductor = StudyConductor(bb)
    worker = StudyWorkerPipeline(bb)

    bb.load_document(doc, goal_mode="exam_cram")
    old_epoch = bb.current_epoch()
    comp = worker.compile_document_sync(use_llm=False)
    assert comp["plan_count"] >= 3
    assert comp["notes_added"] >= 1

    # Before user clicks read, conductor tells DeepSeek user hasn't read the spotlight line
    brief1 = conductor.build_voice_brief()
    assert brief1["reading_state"] == "not_read_yet"
    assert len(json.dumps(brief1, ensure_ascii=False).encode("utf-8")) < 2450

    # User looks at a wrong line -> conductor detects `looking_wrong_line`
    wrong_id = doc.anchors[-1].anchor_id
    bb.record_user_focus(anchor_id=wrong_id, status="viewing")
    brief_wrong = conductor.build_voice_brief()
    assert brief_wrong["reading_state"] == "looking_wrong_line"

    # User confirms reading the spotlight line -> conductor switches to `read_confirmed`
    active_id = brief1["active_anchor"]["id"]
    bb.record_user_focus(anchor_id=active_id, status="read")
    brief_read = conductor.build_voice_brief()
    assert brief_read["reading_state"] == "read_confirmed"

    # Epoch guard rejects stale spotlight update from an older worker turn
    bb.set_spotlight(doc.anchors[2].anchor_id, note="Bước mới")
    ok_stale, _ = bb.set_spotlight(doc.anchors[0].anchor_id, expected_epoch=old_epoch)
    assert ok_stale is False

    # Drill + offline rubric evaluation automatically logs gap & patches live notes
    bb.set_drill(
        question="Phân tích nhanh 5 mục Câu 3",
        rubric=[
            "Khách thể: sức khỏe và ATGT",
            "Chủ thể: đủ năng lực trách nhiệm pháp lý",
            "Trách nhiệm pháp lý: hình sự và dân sự",
        ],
    )
    eval_res = worker.evaluate_drill_sync("Khách thể là sức khỏe và ATGT, chủ thể là Nam", use_llm=False)
    assert eval_res["score"] < eval_res["max_score"]
    assert len(eval_res["missing_points"]) >= 1

    snap = bb.snapshot()
    assert len(snap["knowledge_gaps"]) >= 1
    assert any(n["tag"] == "gap_fix" for n in snap["live_notes"])
    exported = bb.export_markdown()
    assert "Lỗi hay vấp" in exported


def test_study_board_mcp_end_to_end(tmp_path: Path) -> None:
    srv = MCPStdioServer(
        name="eris_stage",
        command=[sys.executable, str(ROOT / "tools" / "interactive_stage" / "server.py"), "--port", "0"],
        env={"ERIS_STAGE_NO_AUTOLAUNCH": "1"},
    )
    try:
        tools = srv.start()
        names = {t["name"] for t in tools}
        assert {"study_load_doc", "study_spotlight", "study_drill", "study_patch_note", "study_brief"} <= names

        loaded = json.loads(
            srv.call_tool(
                "study_load_doc",
                {
                    "path_or_text": str(ROOT / "data" / "study_samples" / "pldc_sample.md"),
                    "goal_mode": "exam_cram",
                },
            )
        )
        assert loaded["ok"] is True
        assert loaded["anchor_count"] >= 10
        base_url = loaded["url"].rstrip("/")
        first_id = loaded["brief"]["active_anchor"]["id"]

        # Simulate user clicking "Đã đọc" on the Stage UI
        focus_res = _http_post(f"{base_url}/api/study/focus", {"anchor_id": first_id, "status": "read"})
        assert focus_res["ok"] is True
        assert focus_res["brief"]["reading_state"] == "read_confirmed"

        # Patch a live note via MCP and verify markdown export endpoint
        patch_res = json.loads(
            srv.call_tool(
                "study_patch_note",
                {"title": "Bẫy Câu 2", "content": "Luôn ghi rõ Quy định: Ẩn trong BLHS.", "tag": "trap"},
            )
        )
        assert patch_res["ok"] is True

        with urllib.request.urlopen(f"{base_url}/api/study/export", timeout=3) as resp:
            md = resp.read().decode("utf-8")
            assert "Bẫy Câu 2" in md
        with urllib.request.urlopen(f"{base_url}/api/study/notebook", timeout=3) as resp:
            notebook = Path(json.load(resp)["path"])
        assert notebook.is_file() and notebook.parent == tmp_path / "data" / "study_notebooks"
        assert any((tmp_path / ".eris_home" / "study_sessions").glob("*.json"))
    finally:
        srv.close()
