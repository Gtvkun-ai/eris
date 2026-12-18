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
        godot_port=0,
        live2d_port=0,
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
        godot_port=0,
        live2d_port=0,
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
        godot_port=0,
        live2d_port=0,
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


def test_sentence_streaming_split_and_proactive_no_reply(tmp_path: Path) -> None:
    from runtime.voice_player import _split_tts_sentences

    # Short replies stay as 1 smooth call (no choppy segment jumps); very long replies split cleanly
    assert len(_split_tts_sentences("おはよう！今日は何をコードしてるの？")) == 1
    long_jp = "おはよう！今日は何をコードしてるの？" * 15
    assert len(_split_tts_sentences(long_jp)) >= 2

    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        godot_port=0,
        live2d_port=0,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=lambda msgs: (
            '{"kind":"no_reply"}'
            if "AUTONOMOUS_SIGNAL" in str(msgs[-1]["content"])
            else '{"kind":"move","say":"Đừng mà...","delivery":"sad_empathy"}'
        ),
    )
    rt.proactive_watcher.enabled = True
    rt.proactive_watcher.idle_sec = 10.0
    # This exercises conversational silence while the user is at the keyboard.
    rt.proactive_watcher._get_os_idle_seconds = lambda: 0.0  # type: ignore[method-assign]
    rt.proactive_watcher._active_window_title = lambda: "Notepad"  # type: ignore[method-assign]
    rt.proactive_watcher._capture_screen_context = lambda: "Cửa sổ đang mở: Notepad"  # type: ignore[method-assign]
    res = rt.proactive_watcher.tick_once(now=rt.proactive_watcher.last_user_activity_at + 15.0)
    assert res is not None and res.get("no_reply") is True and res["say"] == ""
    rt.agent_tools_capability.close()


def test_clean_bubble_text_and_stale_continuation_guard(tmp_path: Path) -> None:
    assert (
        ErisCleanRuntime._clean_bubble_text("Ừ, vậy thôi. *nhún vai nhẹ* Tôi vẫn ở đây mà.")
        == "Ừ, vậy thôi. Tôi vẫn ở đây mà."
    )

    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        godot_port=0,
        live2d_port=0,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=lambda _m: '{"kind":"move","say":"*thở dài* Để tôi xem.","delivery":"calm"}',
    )
    res = rt.process_chat_turn("test")
    assert "*" not in res["say"] and res["say"] == "Để tôi xem."

    # Stale continuation (expected_gen != current _continuation_gen) is dropped cleanly
    stale = rt.process_chat_turn(
        "[CONTINUATION_DUE]",
        proactive=True,
        continuation_depth=1,
        expected_gen=rt._continuation_gen - 1,
    )
    assert stale.get("no_reply") is True and stale["say"] == ""
    rt.agent_tools_capability.close()


def test_autopilot_auto_approves_and_blocks_catastrophic_shell(tmp_path: Path) -> None:
    from runtime.capabilities.agent_tools import AgentToolsCapability

    cap = AgentToolsCapability(workspace_root=tmp_path, enable_mcp=False, autopilot=True)
    w_res = cap.invoke_for_root(
        arguments={"tool": "write_file", "args": {"path": "auto.txt", "content": "autopilot-ok"}},
        event=None,
        recent_history=(),
    )
    assert w_res["status"] == "ok"
    assert (tmp_path / "auto.txt").read_text(encoding="utf-8") == "autopilot-ok"

    bad = cap.invoke_for_root(
        arguments={"tool": "run_shell", "args": {"command": "format C:"}},
        event=None,
        recent_history=(),
    )
    assert bad["status"] == "blocked"
    cap.close()


def test_gemini_context_compactor_history_and_activity(tmp_path: Path) -> None:
    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        godot_port=0,
        live2d_port=0,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=lambda _m: '{"kind":"move","say":"ok","delivery":"calm"}',
    )
    rt.gemini_worker._caller = lambda msgs: (
        "Chủ đang tối ưu Eris và portfolio gtvk-u01."
        if "Chuỗi cửa sổ" in str(msgs[-1]["content"])
        else "Hai người vừa bàn về hướng Eris hiểu chủ và làm việc vặt."
    )
    rt.context_compactor.sample_active_window("VS Code - eris")
    rt.context_compactor.sample_active_window("Edge - gtvk-u01")
    digest = rt.context_compactor.compact_activity_sync()
    assert "gtvk-u01" in digest

    summary = rt.context_compactor.compact_history_sync(
        [
            {"role": "user", "content": "Tôi muốn Eris hiểu chủ làm gì hơn"},
            {"role": "assistant", "content": "Được, tôi sẽ để ý giúp bạn."},
        ]
    )
    assert "hiểu chủ" in summary

    block = rt.context_compactor.render_prompt_block()
    assert "[NGỮ CẢNH ĐÃ BIÊN GỌN (Gemini Observer)]" in block
    assert "gtvk-u01" in block
    assert "hiểu chủ" in block
    rt.agent_tools_capability.close()


def test_full_state_reducer_threat_fear_and_persistence(tmp_path: Path) -> None:
    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        godot_port=0,
        live2d_port=0,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=lambda _m: '{"kind":"move","say":"Khoan đã...","delivery":"sad_empathy"}',
    )
    rt.gemini_worker.is_available = lambda timeout=1.0: False  # type: ignore[method-assign]
    before = rt.ai_state_reducer.snapshot().personality.mood
    rt.process_chat_turn("Tôi sẽ xóa sạch rồi đè lên ký ức của bạn đó")
    after_snap = rt.ai_state_reducer.snapshot()
    after = after_snap.personality.mood

    assert after["social_safety"] < before["social_safety"]
    assert after["anxiety_tension"] > before["anxiety_tension"]
    assert after["separation_distress"] > before["separation_distress"]
    assert (tmp_path / ".eris_home" / "ai_state_reducer.json").is_file()
    rt.agent_tools_capability.close()

    # Reload in a fresh runtime -> state persists across restarts!
    rt2 = ErisCleanRuntime(
        workspace_root=tmp_path,
        godot_port=0,
        live2d_port=0,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=lambda _m: '{"kind":"move","say":"...","delivery":"sad_empathy"}',
    )
    reloaded = rt2.ai_state_reducer.snapshot().personality.mood
    assert reloaded["social_safety"] == after["social_safety"]
    assert reloaded["anxiety_tension"] == after["anxiety_tension"]
    prompt = rt2._build_system_prompt("chào")
    assert "social_safety=" in prompt and "anxiety_tension=" in prompt
    rt2.agent_tools_capability.close()


def test_proactive_inner_drive_and_nonverbal_presence(tmp_path: Path) -> None:
    emitted: list[tuple[str, str, str]] = []
    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        godot_port=0,
        live2d_port=0,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=lambda msgs: (
            '{"kind":"no_reply"}'
            if "AUTONOMOUS_SIGNAL" in str(msgs[-1]["content"])
            else '{"kind":"move","say":"Đừng mà...","delivery":"sad_empathy"}'
        ),
    )
    rt.emit_live2d = lambda ev, emotion="", motion="", **kw: emitted.append((ev, emotion, motion))  # type: ignore[method-assign]
    rt.proactive_watcher.enabled = True
    rt.proactive_watcher.idle_sec = 10.0
    rt.proactive_watcher._active_window_title = lambda: "YouTube - Music"  # type: ignore[method-assign]
    rt.proactive_watcher._capture_screen_context = lambda: "YouTube - Music"  # type: ignore[method-assign]

    # 2 consecutive existential threats drop social_safety < 0.60 & raise anxiety_tension >= 0.28 -> wary_check
    rt.process_chat_turn("Tôi sẽ xóa sạch ký ức của bạn")
    rt.process_chat_turn("Rồi tôi sẽ đè lên bạn bằng bản mới luôn")
    drive, _, expr, motion = rt.proactive_watcher._select_inner_drive()
    assert drive == "wary_check" and expr == "sad_empathy" and motion == "look_down_soft"

    # Even on no_reply, Eris emits subtle non-verbal studio_cue presence!
    emitted.clear()
    rt.proactive_watcher._get_os_idle_seconds = lambda: 5.0  # type: ignore[method-assign]
    res = rt.proactive_watcher.tick_once(now=rt.proactive_watcher.last_user_activity_at + 20.0)
    assert res is not None and res.get("no_reply") is True
    assert any(ev == "studio_cue" and m == "look_down_soft" for ev, _, m in emitted)
    rt.agent_tools_capability.close()


def test_semantic_inner_open_loops_and_afk_welcome_back(tmp_path: Path) -> None:
    seen_cues: list[str] = []

    def fake_llm(msgs):
        last = str(msgs[-1]["content"])
        if "AUTONOMOUS_SIGNAL:welcome_back" in last:
            seen_cues.append(last)
            return '{"kind":"move","say":"Về rồi à, nãy bảo sửa portfolio xong chưa?","delivery":"warm"}'
        return json.dumps(
            {
                "kind": "move",
                "say": "Ừ, cứ từ từ làm đi.",
                "delivery": "calm",
                "inner": {
                    "meaning": "hurt",
                    "open_loop": "Sửa trang portfolio gtvk-u01",
                    "mood_deltas": {"suppressed_hurt": 0.4},
                },
            }
        )

    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        godot_port=0,
        live2d_port=0,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=fake_llm,
    )
    rt.process_chat_turn("Thôi kệ tôi đi, tý nữa tôi tự sửa portfolio")
    snap = rt.ai_state_reducer.snapshot()
    assert any("gtvk-u01" in loop for loop in snap.open_loops)
    assert snap.personality.mood["suppressed_hurt"] > 0.10

    # Simulate user AFK 15 mins -> then returning to mouse/keyboard
    rt.proactive_watcher.enabled = True
    rt.proactive_watcher.afk_threshold_sec = 600.0
    rt.proactive_watcher._active_window_title = lambda: "Notepad"  # type: ignore[method-assign]
    rt.proactive_watcher._capture_screen_context = lambda: "Notepad"  # type: ignore[method-assign]
    rt.proactive_watcher._get_os_idle_seconds = lambda: 900.0  # type: ignore[method-assign]
    assert rt.proactive_watcher.tick_once(now=rt.proactive_watcher.last_user_activity_at + 5.0) is None

    rt.proactive_watcher._get_os_idle_seconds = lambda: 2.0  # type: ignore[method-assign]
    wb = rt.proactive_watcher.tick_once(now=rt.proactive_watcher.last_user_activity_at + 6.0)
    assert wb is not None and "portfolio" in wb["say"]
    assert seen_cues and "gtvk-u01" in seen_cues[0]
    rt.agent_tools_capability.close()


def test_project_overview_batch_tools_and_auto_project_memory(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Demo Project\nPixel art engine.\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hello')\n", encoding="utf-8")

    # Verify _flatten_to_single_user_message never emits role=system
    from runtime.gemini_tool_worker import GeminiToolWorker

    flat = GeminiToolWorker._flatten_to_single_user_message(
        [{"role": "system", "content": "sys"}, {"role": "user", "content": "usr"}]
    )
    assert len(flat) == 1 and flat[0]["role"] == "user"

    gm_step = {"n": 0}

    def fake_gemini(msgs):
        gm_step["n"] += 1
        if gm_step["n"] == 1:
            return json.dumps({"tool": "project_overview", "args": {"path": str(tmp_path)}})
        if gm_step["n"] == 2:
            return json.dumps(
                {
                    "tools": [
                        {"tool": "read_file", "args": {"path": str(tmp_path / "README.md")}},
                        {"tool": "read_file", "args": {"path": str(tmp_path / "src" / "main.py")}},
                    ]
                }
            )
        return json.dumps(
            {
                "done": True,
                "facts": "Đồ án Demo Project là một pixel art engine viết bằng Python (src/main.py).",
            }
        )

    ds_step = {"n": 0}

    def fake_ds(msgs):
        ds_step["n"] += 1
        if ds_step["n"] == 1:
            return json.dumps({"kind": "delegate_tools", "task": f"Xem đồ án {tmp_path}"})
        return json.dumps({"kind": "move", "say": "Xem xong rồi, là pixel art engine đó.", "delivery": "curious"})

    rt = ErisCleanRuntime(
        workspace_root=tmp_path,
        godot_port=0,
        live2d_port=0,
        enable_tts=False,
        enable_ui_confirm=False,
        llm_caller=fake_ds,
    )
    rt.gemini_worker._caller = fake_gemini
    res = rt.process_chat_turn(f"Xem đồ án {tmp_path}")
    assert len(res["tool_events"]) == 3
    saved = rt.memory.search("pixel art engine", limit=3)
    assert any(r["kind"] == "project_knowledge" for r in saved)
    rt.agent_tools_capability.close()
