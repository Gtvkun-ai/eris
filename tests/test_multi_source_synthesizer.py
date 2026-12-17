# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from runtime.agent_tools.mcp_client import MCPStdioServer
from runtime.study_orchestrator import MultiSourceSynthesizer, StudyBlackboard, fetch_source, split_raw_sources


def test_fetch_source_honest_paywall_and_open_html() -> None:
    def fake_http(url: str) -> tuple[int, str]:
        if "blocked" in url:
            return 403, "Forbidden"
        if "paywall" in url:
            return (
                200,
                "<html><head><title>Paper Title</title><meta name='description' content='Short abstract about laptops.'></head>"
                "<body><p>Subscribe to read full text.</p></body></html>",
            )
        return (
            200,
            "<html><head><title>UChicago AI Strategy</title></head><body>"
            + "<p>First-year classrooms ban laptops to protect deep analytical thinking and dialogue.</p>" * 8
            + "</body></html>",
        )

    open_src = fetch_source("https://example.edu/open", index=1, http_get=fake_http)
    assert open_src.status == "full_text"
    assert "UChicago AI Strategy" in open_src.title

    pw_src = fetch_source("https://journal.org/paywall", index=2, http_get=fake_http)
    assert pw_src.status == "abstract_only"
    assert pw_src.warning

    blk_src = fetch_source("https://journal.org/blocked", index=3, http_get=fake_http)
    assert blk_src.status == "blocked"
    assert "HTTP 403" in blk_src.warning


def test_two_pass_synthesizer_with_mock_llm_and_offline_fallback() -> None:
    bb = StudyBlackboard(session_id="synth_test")
    calls: list[str] = []

    def fake_llm(prompt: str) -> str:
        calls.append(prompt)
        if "Trích xuất ngắn gọn nội dung nguồn sau" in prompt:
            return json.dumps(
                {
                    "claim": "Học sinh cần tự tư duy trước khi dùng AI kiểm chứng.",
                    "evidence": "Thí điểm lớp học không laptop năm nhất giúp tăng chiều sâu lập luận.",
                    "caveat": "",
                },
                ensure_ascii=False,
            )
        return (
            "# Báo cáo tổng hợp: Giáo dục AI\n\n"
            "## 1. Trục tư tưởng cốt lõi\n"
            "- [1] Tự suy nghĩ trước, dùng AI để phản biện và mở rộng.\n\n"
            "## 2. Góc nhìn đối lập & Bằng chứng\n"
            "- [1] ủng hộ viết tay, nhưng [2] lưu ý không nên cực đoan cấm hoàn toàn.\n\n"
            "## 3. Kết luận hành động\n"
            "- Tách rõ giai đoạn tự làm và giai đoạn dùng AI.\n\n"
            "## 4. Danh mục nguồn & Độ tin cậy\n"
            "- [1] Nguồn 1 (`full_text`)\n"
            "- [2] Nguồn 2 (`blocked`) — Lưu ý: cần kiểm chứng trực tiếp.\n"
        )

    def fake_http(url: str) -> tuple[int, str]:
        return 403, "Blocked"

    synth = MultiSourceSynthesizer(bb, llm_caller=fake_llm, http_get=fake_http)
    res = synth.synthesize_into_blackboard(
        topic="Giáo dục trong kỷ nguyên AI",
        raw_sources=[
            str(ROOT / "data" / "study_samples" / "pldc_sample.md"),
            "https://locked-journal.example/paper",
        ],
        goal_mode="deep_mastery",
        use_llm=True,
    )
    assert res["ok"] is True
    assert res["engine"] == "gemini"
    assert res["source_count"] == 2
    snap = bb.snapshot()
    assert snap["document"] is not None
    assert any(n["tag"] == "trap" for n in snap["live_notes"])
    assert snap["active_drill"] is not None
    assert len(calls) == 2  # Pass 1 on open file + Pass 2 synthesis (blocked URL skipped in Pass 1)


def test_split_raw_sources_and_mcp_synthesize_tool() -> None:
    urls = split_raw_sources("https://a.com/1\nhttps://b.com/2\n")
    assert urls == ["https://a.com/1", "https://b.com/2"]

    srv = MCPStdioServer(
        name="eris_stage",
        command=[sys.executable, str(ROOT / "tools" / "interactive_stage" / "server.py"), "--port", "0"],
        env={"ERIS_STAGE_NO_AUTOLAUNCH": "1", "ERIS_STAGE_OFFLINE_WORKER": "1"},
    )
    try:
        tools = srv.start()
        names = {t["name"] for t in tools}
        assert "study_synthesize_sources" in names
        assert "study_from_clipboard" in names
        out = json.loads(
            srv.call_tool(
                "study_synthesize_sources",
                {
                    "topic": "Ôn tập Pháp luật đại cương",
                    "sources": [
                        str(ROOT / "data" / "study_samples" / "pldc_sample.md"),
                        "Ghi chú thêm: Nhớ phân biệt Chế tài Ẩn và Không có chế tài.",
                    ],
                    "goal_mode": "exam_cram",
                },
            )
        )
        assert out["ok"] is True
        assert out["source_count"] == 2
        assert out["anchor_count"] >= 6
        assert out["brief"]["reading_state"] == "not_read_yet"
    finally:
        srv.close()
