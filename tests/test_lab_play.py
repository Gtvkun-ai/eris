"""Natural discovery of physics labs. All decisions use a local fake writer."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from runtime.conversation.lab_play import LabPlay  # noqa: E402
from runtime.eris_core import ErisCleanRuntime  # noqa: E402
from tools.interactive_stage import server  # noqa: E402


@pytest.fixture
def player(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "WORKSPACE_ROOT", tmp_path)
    monkeypatch.setenv("ERIS_STAGE_OFFLINE_WORKER", "1")
    monkeypatch.setenv("ERIS_STAGE_NO_WAKEUP", "1")
    desk = server.StageHub(port=0, auto_launch=False)
    prompts, replies = [], []

    def writer(messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(replies.pop(0))

    rt = ErisCleanRuntime(workspace_root=tmp_path, llm_caller=writer, godot_port=0, live2d_port=0,
                          enable_ui_confirm=False, enable_tts=False)
    try:
        for name in ("lab_action", "lab_state", "stage_show"):
            rt.agent_tools_capability.registry.register(
                name="mcp_eris_stage_" + name, parameters={}, description=name,
                handler=lambda _name=name, **kw: server.dispatch_tool_call(desk, _name, kw),
            )

        def turn(text, say, *cues, proactive=False):
            replies.append({"kind": "move", "say": say, "stage_cues": cues})
            rt.process_chat_turn(text, proactive=proactive)
            return prompts[-1]

        yield desk, turn
    finally:
        rt.agent_tools_capability.close()


def started(desk, actions):
    until = time.monotonic() + 3
    while time.monotonic() < until:
        if desk.lab_state().get("pending") == actions:
            return desk.snapshot()
        time.sleep(.02)
    pytest.fail(f"Missing play sequence {desk.lab_state()}")


def test_invitation_then_bare_assent(player):
    desk, turn = player
    prompt = turn("hôm nay tự dưng chả biết làm gì", "Thử xem cái cầu chịu được mấy thùng không?", {"op": "invite"})
    assert '[RỦ CHƠI]' in prompt and not desk.lab_state()
    prompt = turn("ừ", "Để tôi dời thùng này ra mép đã.")
    assert "[LỜI RỦ ĐANG CHỜ]" in prompt
    snap = started(desk, ["place"])
    assert snap["scene"] == "bridge" and snap["lab"]["pending"][0]["target"] == "crate_3"


def test_eris_chooses_then_changes_scene(player):
    desk, turn = player
    turn("bày trò gì đi, tùy bà đấy", "Tôi dời thùng này, thử dồn tải vào giữa xem.", {"op": "play"})
    first = started(desk, ["place"])
    turn("có gì khác không", "Thử cho hai xe đâm nhau đi.", {"op": "play"})
    second = started(desk, ["heavy", "launch"])
    assert second["scene"] == "collision" and first["lab"]["run"] != second["lab"]["run"]


def test_offer_can_be_declined_or_accepted_without_naming_a_scene(player):
    desk, turn = player
    turn("[AUTONOMOUS_SIGNAL:break]", "Thử tắt lực hút xem sao?", {"op": "invite", "scene": "orbit"}, proactive=True)
    turn("thôi. nhắc lại câu trước đi", "Câu về Java ấy à?")
    assert "[LỜI RỦ ĐANG CHỜ]" not in turn("ừ", "Tôi nói tiếp đây.")
    assert not desk.lab_state()
    turn("chán", "Thử tắt lực hút xem sao?", {"op": "invite", "scene": "orbit"})
    turn("nghe vô trách nhiệm đấy, triển", "Để ý cái vệ tinh nhé.", {"op": "play"})
    assert started(desk, ["point"])["scene"] == "orbit"


def test_expired_offer_and_background_events_do_not_start_games():
    play = LabPlay()
    play.enabled = True
    play.remember("bridge", [])
    play.expires = time.monotonic() - 1
    assert play.resolve([], reply="ok", proactive=False, idle=False) == ([], "")
    for cue in ({"op": "play"}, {"op": "show", "scene": "bridge"}):
        assert play.resolve([cue], reply="", proactive=True, idle=True) == ([], "")
