# -*- coding: utf-8 -*-
"""End-to-end offline tests for the ultra-clean Eris v2 Core (preserving 100% of v1 gems)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from runtime.eris_core import ErisCleanRuntime


def test_clean_core_chat_tools_and_infj_soul(tmp_path: Path) -> None:
    (tmp_path / "demo.txt").write_text("ERIS_V2_CLEAN_OK\n", encoding="utf-8")
    calls = {"n": 0}

    def fake_llm(messages):
        calls["n"] += 1
        sys_msg = messages[0]["content"]
        assert "INFJ" in sys_msg
        assert "agent_tools" in sys_msg
        if calls["n"] == 1:
            return json.dumps({
                "kind": "use_capability",
                "capability": "agent_tools",
                "arguments": {"tool": "read_file", "args": {"path": "demo.txt"}},
            })
        assert any("ERIS_V2_CLEAN_OK" in m["content"] for m in messages)
        return json.dumps({
            "kind": "move",
            "say": "Đọc rồi nhé, trong đó ghi ERIS_V2_CLEAN_OK đấy.",
            "speech_ja": "読んだよ。",
            "delivery": "smirk_minor",
        })

    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=fake_llm,
    )
    res = rt.process_chat_turn("Đọc file demo.txt xem")
    assert "ERIS_V2_CLEAN_OK" in res["say"]
    assert res["expression"] == "smirk_minor"
    assert len(res["tool_events"]) == 1
    assert res["tool_events"][0]["status"] == "ok"
    rt.agent_tools_capability.close()


def test_clean_core_body_interaction_preserves_infj_tiers(tmp_path: Path) -> None:
    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=lambda _m: '{"kind":"move","say":"Ủa gì vậy?","delivery":"blush_affection"}',
    )
    from runtime.body_interaction import evaluate_body_interaction

    outcome = evaluate_body_interaction(rt, "pat_head")
    assert outcome is not None
    assert outcome.action == "pat_head"
    assert outcome.immediate_expression
    rt.agent_tools_capability.close()


def test_dual_brain_deepseek_delegates_tools_to_gemini_docker(tmp_path: Path) -> None:
    (tmp_path / "secret_note.txt").write_text("GEMINI_WORKER_VERIFIED_99\n", encoding="utf-8")
    ds_calls = {"n": 0}
    gm_calls = {"n": 0}

    def fake_deepseek(messages):
        ds_calls["n"] += 1
        if ds_calls["n"] == 1:
            return json.dumps({"kind": "delegate_tools", "task": "Đọc file secret_note.txt"})
        assert any("GEMINI_WORKER_VERIFIED_99" in str(m.get("content", "")) for m in messages)
        return json.dumps({"kind": "move", "say": "Gemini soi xong rồi, ghi là GEMINI_WORKER_VERIFIED_99 đó.", "delivery": "curious"})

    def fake_gemini(messages):
        gm_calls["n"] += 1
        if gm_calls["n"] == 1:
            return json.dumps({"tool": "read_file", "args": {"path": "secret_note.txt"}})
        assert any("GEMINI_WORKER_VERIFIED_99" in str(m.get("content", "")) for m in messages)
        return json.dumps({"done": True, "facts": "File secret_note.txt chứa GEMINI_WORKER_VERIFIED_99."})

    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=fake_deepseek,
    )
    rt.gemini_worker._caller = fake_gemini
    res = rt.process_chat_turn("Kiểm tra secret_note.txt giúp tôi")
    assert "GEMINI_WORKER_VERIFIED_99" in res["say"]
    assert res["expression"] == "curious"
    assert len(res["tool_events"]) == 1
    assert ds_calls["n"] == 2 and gm_calls["n"] == 2
    rt.agent_tools_capability.close()
