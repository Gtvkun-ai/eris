# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from runtime.agent_tools.mcp_client import MCPStdioServer
from runtime.study_orchestrator import (
    StudyBackgroundManager,
    StudyBlackboard,
    StudyConductor,
    scan_document_structure,
)


def test_non_blocking_triage_contract_rolling_prefetch_and_living_notebook(tmp_path: Path) -> None:
    sample = ROOT / "data" / "study_samples" / "pldc_sample.md"
    bb = StudyBlackboard(
        session_id="rhythm_test",
        storage_dir=tmp_path / "sessions",
        notebooks_dir=tmp_path / "notebooks",
    )
    conductor = StudyConductor(bb)
    milestones: list[tuple[str, str]] = []
    done_ev = threading.Event()

    def _on_ms(kind: str, summary: str, detail: dict) -> None:
        milestones.append((kind, summary))
        if kind == "triage_done":
            done_ev.set()

    # Slow mock LLM to verify dispatch_triage truly returns immediately without blocking!
    def _slow_mock_llm(prompt: str) -> str:
        time.sleep(0.25)
        if "phân tách cấu trúc tài liệu thành 3 tầng" in prompt:
            return json.dumps(
                {
                    "core_10": [
                        {
                            "id": "core_1",
                            "title": "Cấu trúc Quy phạm PL (Ẩn vs Hiện)",
                            "pain_point": "Hay bị trừ sạch điểm Câu 2 vì không nhận ra Quy định ẩn trong BLHS.",
                            "core_idea": "Điều luật nhảy thẳng từ hành vi sang hình phạt => Quy định bị Ẩn.",
                            "interview_trap": "Nhầm Chế tài Ẩn với Không có chế tài.",
                            "pages": "1",
                            "start_page": 1,
                            "end_page": 1,
                        },
                        {
                            "id": "core_2",
                            "title": "4 Yếu tố cấu thành VPPL + TNPL",
                            "pain_point": "Làm bài tình huống dễ quên mục 5 Trách nhiệm pháp lý.",
                            "core_idea": "Khách thể + Chủ thể (năng lực) + Khách quan (4 ý) + Chủ quan + TNPL.",
                            "interview_trap": "Chỉ ghi TNHS mà quên TNDS bồi thường thiệt hại.",
                            "pages": "1",
                            "start_page": 1,
                            "end_page": 1,
                        },
                    ],
                    "atlas_20": [{"title": "VBQPPL vs VBADPL", "summary": "Chung nhiều lần vs đích danh 1 lần", "pages": "1"}],
                    "reference_70": [{"title": "Danh mục bẫy Câu 1", "pages": "1", "summary": "Tra nhanh khi làm bài mở"}],
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "pain_point": "Bỏ sót mục 5 mất 1đ",
                "core_idea": "Luôn kết cả TNHS lẫn TNDS khi có thiệt hại người/tài sản",
                "real_example": "Say rượu tông gãy chân -> TNHS + bồi thường sức khỏe",
                "interview_trap": "Quên câu có năng lực trách nhiệm pháp lý ở Chủ thể",
            },
            ensure_ascii=False,
        )

    mgr = StudyBackgroundManager(bb, llm_caller=_slow_mock_llm, on_milestone=_on_ms)

    # 1. Dispatch returns IMMEDIATELY (< 0.15s) even though worker sleeps 0.25s
    t0 = time.monotonic()
    res = mgr.dispatch_triage(sample, title="PLDC Thực chiến", use_llm=True, auto_prefetch_first=False)
    elapsed = time.monotonic() - t0
    assert res["accepted"] is True
    assert elapsed < 0.18

    # 2. While worker is spinning, DeepSeek reads `worker_spinning_negotiate` and negotiates contract!
    brief_mid = conductor.build_voice_brief()
    assert brief_mid["reading_state"] == "worker_spinning_negotiate"
    bb.update_learning_contract(
        purpose="Thi cuối kỳ mở sách tuần tới",
        deadline="3 ngày",
        prior_level="Mới xem lướt, chưa quen ráp bài",
        energy="overwhelmed",
        focus_chapters=["Câu 2", "Câu 3"],
    )

    # 3. Wait for background triage milestone
    assert done_ev.wait(timeout=3.0)
    assert any(k == "triage_done" for k, _ in milestones)
    brief_ready = conductor.build_voice_brief()
    assert brief_ready["reading_state"] == "worker_milestone_ready"
    assert len(json.dumps(brief_ready, ensure_ascii=False).encode("utf-8")) <= 2500

    # Verify real .md Living Notebook exists on disk with all 3 tiers + Learning Contract
    nb_path = Path(brief_ready["notebook_path"])
    assert nb_path.is_file()
    nb_text = nb_path.read_text(encoding="utf-8")
    assert "Hợp đồng học tập" in nb_text
    assert "Thi cuối kỳ mở sách tuần tới" in nb_text
    assert "Tầng Lõi (10%" in nb_text
    assert "Tầng Tra cứu (70%" in nb_text

    # 4. Consume inbox + mark core_1 understood with user's own words -> triggers Rolling Prefetch of core_2!
    consumed = bb.consume_ready_inbox()
    assert len(consumed) >= 1
    prog = mgr.mark_topic_and_prefetch_next(
        "core_1",
        status="understood",
        user_own_words="Nếu luật nói làm X thì bị phạt Y ngay thì Quy định đang bị ẩn.",
        use_llm=True,
    )
    assert prog["auto_prefetched_next"] == "core_2"
    time.sleep(0.45)

    snap_after = bb.snapshot()
    assert "core_2" in snap_after["prefetched_topics"]
    updated_nb = nb_path.read_text(encoding="utf-8")
    assert "Nếu luật nói làm X thì bị phạt Y ngay" in updated_nb


def test_mcp_non_blocking_dual_brain_tools() -> None:
    srv = MCPStdioServer(
        name="eris_stage",
        command=[sys.executable, str(ROOT / "tools" / "interactive_stage" / "server.py"), "--port", "0"],
        env={"ERIS_STAGE_NO_AUTOLAUNCH": "1", "ERIS_STAGE_OFFLINE_WORKER": "1", "ERIS_STAGE_NO_WAKEUP": "1"},
    )
    try:
        tools = srv.start()
        names = {t["name"] for t in tools}
        assert {
            "study_dispatch_triage",
            "study_dispatch_scout",
            "study_update_contract",
            "study_progress_topic",
            "study_consume_inbox",
        } <= names

        dispatched = json.loads(
            srv.call_tool(
                "study_dispatch_triage",
                {"path_or_text": str(ROOT / "data" / "study_samples" / "pldc_sample.md"), "title": "PLDC Test"},
            )
        )
        assert dispatched["accepted"] is True

        upd = json.loads(
            srv.call_tool(
                "study_update_contract",
                {"purpose": "Phỏng vấn thực tập", "prior_level": "Core Java", "energy": "normal"},
            )
        )
        assert upd["ok"] is True
        assert upd["brief"]["contract"]["purpose"] == "Phỏng vấn thực tập"
    finally:
        srv.close()


def test_scan_structure_on_real_java_pdf_if_present(tmp_path: Path) -> None:
    pdf_path = Path(
        r"C:\Users\Gtvkun\Downloads\2023_Ch6_7_8_10_Interview_Guide To Clear Java Developer Interview_Contains 250+ Java, Spring-Boot, Microservice Interview Questions.pdf"
    )
    if not pdf_path.is_file():
        return
    struct = scan_document_structure(pdf_path)
    assert struct["total_pages"] == 401
    assert struct["filename_chapter_hints"] == [6, 7, 8, 10]
    by_num = {c["number"]: c for c in struct["chapters"]}
    assert by_num[6]["start_page"] == 173
    assert by_num[7]["start_page"] == 199
    assert by_num[8]["start_page"] == 239
    assert by_num[10]["start_page"] == 266

    # Run deterministic triage: Earned Notebook should NOT prematurely write .md before user learns/saves!
    bb = StudyBlackboard(session_id="real_java_401", notebooks_dir=tmp_path / "notebooks")
    mgr = StudyBackgroundManager(bb)
    res = mgr.run_triage_sync(pdf_path, use_llm=False, auto_prefetch_first=False)
    assert res["ok"] is True
    assert res["core_count"] == 4  # Ch 6, 7, 8, 10 prioritized via filename hints!
    assert res["reference_count"] >= 10  # Remaining chapters cleanly placed in 70% Reference tier
    assert res["notebook_path"] == ""  # Earned Notebook rule: no premature .md file!
    # Real PDF view is auto-pointed to Ch.6 start page (173)!
    snap = bb.snapshot()
    assert snap["pdf_view"]["page"] == 173
    assert snap["pdf_view"]["total_pages"] == 401

    # Private background scout builds a chapter skeleton solely for Eris's voice brief (never cluttering UI)
    scout_res = mgr.run_scout_sync(scope="Ch.6", angle="phỏng vấn nhanh", use_llm=False)
    assert scout_res["ok"] is True
    assert scout_res["start_page"] == 173
    assert len(scout_res["stops"]) >= 2
    brief_after_scout = StudyConductor(bb).build_voice_brief()
    assert brief_after_scout["active_skeleton"]["pages"] == "173-198"
    assert len(brief_after_scout["active_skeleton"]["stops"]) >= 2

    # Once user learns/saves a real note, the .md notebook materializes cleanly on disk!
    bb.patch_live_note(title="Bẫy Singleton", content="Singleton ≠ thread-safe", tag="trap")
    nb_path = Path(bb.snapshot()["notebook_path"])
    assert nb_path.is_file()
    txt = nb_path.read_text(encoding="utf-8")
    assert "SPRING-FRAMEWORK" in txt.upper()
    assert "Bẫy Singleton" in txt
    assert "Tr. 173" in txt


def test_focus_desk_pdf_streaming_highlight_and_concept_tabs() -> None:
    pdf_path = Path(
        r"C:\Users\Gtvkun\Downloads\2023_Ch6_7_8_10_Interview_Guide To Clear Java Developer Interview_Contains 250+ Java, Spring-Boot, Microservice Interview Questions.pdf"
    )
    import urllib.request

    srv = MCPStdioServer(
        name="eris_stage",
        command=[sys.executable, str(ROOT / "tools" / "interactive_stage" / "server.py"), "--port", "0"],
        env={"ERIS_STAGE_NO_AUTOLAUNCH": "1", "ERIS_STAGE_OFFLINE_WORKER": "1", "ERIS_STAGE_NO_WAKEUP": "1"},
    )
    try:
        tools = srv.start()
        names = {t["name"] for t in tools}
        assert {"desk_open_pdf", "desk_highlight", "desk_show_concept", "desk_switch_tab"} <= names

        # 1. Open Concept Card tab
        c_res = json.loads(
            srv.call_tool(
                "desk_show_concept",
                {
                    "title": "Spring IoC & Dependency Injection",
                    "kicker": "CH.6 · KIẾN THỨC NỀN",
                    "markdown": "Thay vì tự `new`, Spring Container tạo và bơm dependency vào qua Constructor.",
                    "trap": "Đừng dùng Field Injection `@Autowired` nếu muốn dễ viết Unit Test.",
                },
            )
        )
        assert c_res["ok"] is True
        assert c_res["tab"] == "concept"
        base_url = c_res["url"].rstrip("/")

        # Verify vendor PDF.js assets are served locally
        with urllib.request.urlopen(f"{base_url}/vendor/pdf.min.mjs", timeout=3) as resp:
            assert resp.status == 200
            assert len(resp.read(1024)) == 1024

        # 2. If real PDF is present, test opening Page 173 + Highlight + HTTP Range streaming (206)
        if pdf_path.is_file():
            p_res = json.loads(
                srv.call_tool(
                    "desk_open_pdf",
                    {
                        "path": str(pdf_path),
                        "page": 173,
                        "highlight_quote": "What is dependency injection?",
                        "highlight_label": "Câu mở đầu Ch.6",
                    },
                )
            )
            assert p_res["ok"] is True
            assert p_res["page"] == 173
            req = urllib.request.Request(f"{base_url}/api/pdf/file", headers={"Range": "bytes=0-1023"})
            with urllib.request.urlopen(req, timeout=3) as resp:
                assert resp.status == 206
                head = resp.read()
                assert head.startswith(b"%PDF-")
    finally:
        srv.close()
