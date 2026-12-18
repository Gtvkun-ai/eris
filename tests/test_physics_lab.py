"""Offline physics lab regressions. Set ERIS_TEST_CHROMIUM to use a local Chromium."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from runtime.agent_tools.mcp_client import MCPStdioServer  # noqa: E402
from runtime.eris_core import ErisCleanRuntime  # noqa: E402
from tools.interactive_stage import server  # noqa: E402


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "WORKSPACE_ROOT", tmp_path)
    monkeypatch.setenv("ERIS_STAGE_OFFLINE_WORKER", "1")
    monkeypatch.setenv("ERIS_STAGE_NO_WAKEUP", "1")
    monkeypatch.setenv("ERIS_STAGE_NO_AUTOLAUNCH", "1")
    return server.StageHub(port=0, auto_launch=False)


def wait_for(read, predicate):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        state = read()
        if predicate(state):
            return state
        time.sleep(0.04)
    pytest.fail(f"Last lab state {state}")


def test_receipts_stale_runs_and_human_events(desk, monkeypatch):
    wakes = []
    monkeypatch.setattr(server, "emit_stage_wakeup", lambda *args: wakes.append(args))
    desk.show_scene(scene="orbit")
    run = desk.lab_state()["run"]
    assert not desk.lab_action("launch")["ok"]
    assert desk.lab_action("boost", run)["queued"] == 1
    assert desk.lab_action("pause", run)["queued"] == 2
    sample = dict(radius=1, speed=.754, circular_speed=.628, radial_speed=0,
                  paused=True, gravity=True, crashed=False, can_undo=True)
    report = {"run": run, "ack": 2, "sample": sample}
    assert not desk.lab_report(dict(report, ack=3))
    assert not desk.lab_report(dict(report, sample=dict(sample, speed=float("nan"))))
    assert not desk.lab_report(dict(report, event="bad"))
    revision = desk.snapshot()["revision"]
    assert desk.lab_report(report)
    assert not desk.lab_report(dict(report, ack=1))
    assert not wakes and desk.snapshot()["revision"] == revision
    assert desk.lab_report(dict(report, event="drag"))
    assert len(wakes) == 1 and wakes[0][0] == "lab"
    assert desk.lab_state()["last_event"]["action"] == "drag"
    desk.show_scene(scene="orbit")
    assert not desk.lab_report(report)
    assert not desk.lab_action("boost", run)["ok"]
    desk.open_study_board()
    assert not desk.lab_state()


def test_offline_eris_uses_lab_measurements_and_ordered_cues(desk, tmp_path):
    prompts = []

    def llm(messages, **kwargs):
        prompts.append(messages[0]["content"])
        cues = [{"op": "show", "scene": "collision"}, {"op": "lab", "action": "heavy"},
                {"op": "lab", "action": "launch", "delay_ms": 80}] if len(prompts) == 1 else []
        return json.dumps({"kind": "move", "say": "Thử nhé.", "stage_cues": cues, "after": "wait_user"})

    rt = ErisCleanRuntime(workspace_root=tmp_path, llm_caller=llm, godot_port=0, live2d_port=0,
                          enable_ui_confirm=False, enable_tts=False)
    try:
        for name in ("stage_show", "lab_action", "lab_state", "study_brief"):
            rt.agent_tools_capability.registry.register(
                name="mcp_eris_stage_" + name, parameters={}, description=name,
                handler=lambda _name=name, **kw: server.dispatch_tool_call(desk, _name, kw),
            )
        rt.process_chat_turn("Cho xem va chạm")
        state = wait_for(desk.lab_state, lambda s: s.get("pending") == ["heavy", "launch"])
        assert "collision" in prompts[0]
        sample = dict(mass_a=1, mass_b=3, velocity_a=-1.5, velocity_b=1.5, restitution=1,
                      collided=True, paused=False, can_undo=True)
        assert desk.lab_report(dict(run=state["run"], ack=2, sample=sample, event="elastic"))
        rt.process_chat_turn("[STAGE_EVENT:lab] Xe B nặng gấp ba")
        assert '"velocity_a": -1.5' in prompts[-1] and '"action": "elastic"' in prompts[-1]
        assert "[ERIS STUDY BOARD" not in prompts[-1]
        assert not any("[STAGE_EVENT:" in m["content"] for m in rt._history)
    finally:
        rt.agent_tools_capability.close()


def test_hand_validation_and_pointer_updates(desk, monkeypatch):
    wakes = []
    monkeypatch.setattr(server, "emit_stage_wakeup", lambda *args: wakes.append(args))
    desk.show_scene(scene="bridge")
    run = desk.lab_state()["run"]
    sample = dict(cargo=3, fallen=0, broken=0, sag_percent=9, paused=False, can_undo=True)
    view = dict(objects={"crate_1": [-120, -15]}, user={"hover": "crate_1"}, eris={})
    report = dict(run=run, ack=0, sample=sample, view=view)
    assert desk.lab_report(report)
    assert not desk.lab_report(dict(report, view=dict(view, user={"holding": ["oops"]})))
    assert not desk.lab_report(dict(report, view=dict(view, objects={"crate_1": [float("inf"), 0]})))
    assert not desk.lab_report(dict(report, view=dict(view, objects={"prompt": [0, 0]})))
    assert not wakes and desk.lab_state()["view"]["user"]["hover"] == "crate_1"
    assert not desk.lab_action("grab", target="joint_2")["ok"]
    assert not desk.lab_action("point", target="satellite")["ok"]
    assert not desk.lab_action("place", target="crate_1", x=266, y=0)["ok"]
    assert desk.lab_action("cut", target="joint_3")["ok"]
    assert desk.lab_report(dict(report, view=dict(view, user={"holding": "crate_1"})))
    assert desk.lab_action("grab", target="crate_1")["error"] == "user_holding"
    assert not wakes
    desk.show_scene(scene="orbit")
    assert not desk.lab_action("place", target="satellite", x=0, y=0)["ok"]
    assert not desk.lab_action("grab", run=run, target="satellite")["ok"]


def test_eris_rechecks_hand_receipt_before_next_decision(desk, tmp_path):
    prompts = []

    def llm(messages, **kwargs):
        prompts.append(messages[0]["content"])
        if len(prompts) == 1:
            return json.dumps({"kind": "move", "say": "Tôi chuyển thùng sang trái.", "after": "continue_self",
                               "stage_cues": [{"op": "lab", "action": "place", "target": "crate_1", "x": -205, "y": -35}]})
        return json.dumps({"kind": "move", "say": "Ông cầm thùng đó rồi, tôi chỉ thùng khác nhé.",
                           "after": "wait_user", "stage_cues": [{"op": "lab", "action": "point", "target": "crate_2"}]})

    rt = ErisCleanRuntime(workspace_root=tmp_path, llm_caller=llm, godot_port=0, live2d_port=0,
                          enable_ui_confirm=False, enable_tts=False)
    try:
        for name in ("lab_action", "lab_state"):
            rt.agent_tools_capability.registry.register(
                name="mcp_eris_stage_" + name, parameters={}, description=name,
                handler=lambda _name=name, **kw: server.dispatch_tool_call(desk, _name, kw),
            )
        desk.show_scene(scene="bridge")
        sample = dict(cargo=3, fallen=0, broken=0, sag_percent=9, paused=False, can_undo=True)
        view = dict(objects={"crate_1": [-120, -15], "crate_2": [65, -45]}, user={"hover": "crate_1"}, eris={})
        report = dict(run=desk.lab_state()["run"], ack=0, sample=sample, view=view)
        assert desk.lab_report(report)
        rt.process_chat_turn("Chuyển thùng này sang bên trái đi")
        wait_for(desk.lab_state, lambda s: s["pending"] == ["place"])
        assert desk.snapshot()["lab"]["pending"][0]["x"] == -205
        assert '"hover": "crate_1"' in prompts[0]
        assert desk.lab_report(dict(report, ack=1, result="taken", event="takeover", target="crate_1",
                                    view=dict(view, user={"holding": "crate_1"})))
        wait_for(desk.lab_state, lambda s: s["pending"] == ["point"])
        assert '"status": "taken"' in prompts[-1] and '"holding": "crate_1"' in prompts[-1]
        assert desk.snapshot()["lab"]["pending"][0]["target"] == "crate_2"
    finally:
        rt.agent_tools_capability.close()



def test_coalesce_until_fall_finishes(desk, monkeypatch, tmp_path):
    wakes = []
    monkeypatch.setattr(server, "emit_stage_wakeup", lambda *args, **kw: wakes.append(kw.get("packet_type", "stage_event")))
    desk.show_scene(scene="bridge")
    run = desk.lab_state()["run"]
    sample = dict(cargo=12, broken=0, fallen=0, sag_percent=16, paused=False, can_undo=True,
                  mode="freeplay", result="playing", cause="none", saves=0, weakest=8, stress_pct=99,
                  peak_pct=99, stable_ms=0, goal=0, weights=[1]*12, braces=[], settled=False, defend=False)
    payload = dict(run=run, ack=0, sample=sample, view={"objects": {}, "user": {}, "eris": {}})
    assert not desk.lab_report(dict(payload, sample=dict(sample, mode="invalid")))
    assert not desk.lab_report(dict(payload, sample=dict(sample, weights=["prompt"])))
    assert desk.lab_report(dict(payload, event="drop"))
    assert desk.lab_action("drop")["error"] == "cargo_limit"
    sample.update(broken=1, cause="manual", weakest=0)
    assert desk.lab_report(dict(payload, event="cut", target="joint_8"))
    desk._state["lab"]["quiet_at"] = 0
    assert desk.lab_report(payload)
    sample.update(fallen=12)
    assert desk.lab_report(payload)
    assert "lab_activity" in wakes and "stage_event" not in wakes
    desk._state["lab"]["quiet_at"] = 0
    sample.update(settled=True)
    assert desk.lab_report(payload) and desk.lab_report(payload)
    assert wakes.count("stage_event") == 1
    event = desk.lab_state()["last_event"]
    assert event["sample"]["fallen"] == 0 and event["after"]["fallen"] == 12
    trace = next((tmp_path / "logs").glob("lab_events_*.jsonl"))
    outcome = json.loads(trace.read_text(encoding="utf-8").splitlines()[-1])
    assert outcome["actions"] == ["drop", "cut"] and outcome["sample"]["fallen"] == 12


def test_lab_activity_interrupts_own_turn_without_calling_model(tmp_path, monkeypatch):
    rt = ErisCleanRuntime(workspace_root=tmp_path, llm_caller=lambda *_: pytest.fail("unexpected model call"),
                          godot_port=0, live2d_port=0, enable_ui_confirm=False, enable_tts=False)
    stops = []
    monkeypatch.setattr(rt.voice, "cancel_current", lambda: stops.append(True))
    try:
        rt._lab_voice_run = rt._lab_run = "active"
        gen = rt._continuation_gen
        for run in ("older", "active"):
            rt.handle_packet({"type": "lab_activity", "detail": {"run": run, "broken": True}})
        assert stops == [True] and rt._continuation_gen == gen+1
        assert rt.process_chat_turn("old", proactive=True, expected_gen=gen)["no_reply"]
    finally:
        rt.agent_tools_capability.close()


def test_browser_and_stdio_mcp_roundtrip(desk, tmp_path, monkeypatch):
    monkeypatch.setenv("ERIS_STAGE_TRACE_DIR", str(tmp_path / "trace"))
    pw = pytest.importorskip("playwright.sync_api")
    exe = os.getenv("ERIS_TEST_CHROMIUM")
    with pw.sync_playwright() as playwright:
        if not exe and not Path(playwright.chromium.executable_path).is_file():
            pytest.skip("Install Chromium or set ERIS_TEST_CHROMIUM")
        browser = playwright.chromium.launch(headless=True, executable_path=exe)
        mcp = MCPStdioServer("eris_stage", [sys.executable, str(Path(server.__file__)), "--port", "0"])

        def call(tool, **kwargs):
            return json.loads(mcp.call_tool(tool, kwargs))

        def read():
            return call("lab_state")

        def measured(predicate):
            return wait_for(read, lambda s: s.get("sample") and not s["pending"] and predicate(s["sample"]))

        try:
            names = {tool["name"] for tool in mcp.start()}
            assert {"lab_action", "lab_state"} <= names
            page = browser.new_page(viewport={"width": 960, "height": 660})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(5000)
            scene = call("stage_show", scene="orbit", params={"paused": True})
            page.goto(scene["url"])
            measured(lambda s: s["paused"])
            sent = []

            def intercept(route):
                sent.append(route.request.post_data_json)
                route.fulfill(status=202, json={"ok": True})

            page.route("**/api/desk/ask", intercept)
            page.fill("#focusAskInput", "Cứu nó đi")
            page.press("#focusAskInput", "Enter")
            page.wait_for_timeout(150)
            assert sent == [{"question": "Cứu nó đi"}]
            canvas = page.locator("#stageCanvas")
            box = canvas.bounding_box()
            x = box["x"] + box["width"] / 2
            y = box["y"] + box["height"] / 2 + 15
            radius = min(box["width"] - 30, box["height"] - 80) * 125 / 360
            page.mouse.move(x + radius, y)
            page.mouse.down()
            page.mouse.move(x + radius * .7, y)
            page.mouse.up()
            state = measured(lambda s: .67 < s["radius"] < .73)
            assert state["last_event"]["action"] == "drag"
            page.click('[data-action="undo"]')
            measured(lambda s: s["radius"] == 1)
            page.click('[data-action="gravity_off"]')
            measured(lambda s: not s["gravity"])
            call("lab_action", action="rescue")
            measured(lambda s: s["gravity"] and not s["paused"])
            page.wait_for_timeout(1400)
            state = measured(lambda s: .99 < s["radius"] < 1.01 and abs(s["radial_speed"]) < .01)
            assert state["ack"] == 1 and state["last_event"]["action"] == "gravity_off"
            call("lab_action", action="pause")
            call("lab_action", action="boost")
            measured(lambda s: s["paused"] and .74 < s["speed"] < .77)
            call("stage_ask", question="Nhanh hơn bao nhiêu?")
            page.wait_for_timeout(250)
            assert .74 < read()["sample"]["speed"] < .77
            page.click('[data-scene="collision"]')
            wait_for(read, lambda s: s.get("scene") == "collision")
            for action in ("heavy", "launch"):
                assert call("lab_action", action=action)["ok"]
            state = measured(lambda s: s["collided"])
            assert state["sample"]["velocity_a"] == pytest.approx(-1.5, abs=.01)
            assert state["sample"]["velocity_b"] == pytest.approx(1.5, abs=.01)
            page.click('[data-action="inelastic"]')
            measured(lambda s: not s["collided"] and s["restitution"] == 0)
            page.click('[data-action="launch"]')
            state = measured(lambda s: s["collided"])
            assert state["sample"]["velocity_a"] == pytest.approx(.75, abs=.01)
            assert state["sample"]["velocity_b"] == pytest.approx(.75, abs=.01)
            opened = call("stage_show", scene="bridge", params={"paused": True})
            measured(lambda s: s.get("cargo") == 3)
            box = canvas.bounding_box()
            scale = min(box["width"] / 900, box["height"] / 440)
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(x - 120 * scale, y - 96 * scale)
            page.mouse.down()
            page.mouse.move(x, y - 60 * scale)
            page.mouse.up()
            wait_for(read, lambda s: (s.get("last_event") or {}).get("action") == "drag")
            page.click('[data-action="undo"]')
            measured(lambda s: not s["can_undo"])
            call("lab_action", action="resume")
            call("lab_action", action="drop")
            measured(lambda s: s["cargo"] == 4 and s["sag_percent"] > 0)
            page.keyboard.press("f")
            assert not page.is_visible("#labTools")
            page.keyboard.press("Escape")
            assert page.is_visible("#labTools") and read()["run"] == opened["run"]
            page.click('[data-action="cut"]')
            state = measured(lambda s: s["broken"] == 1 and s["fallen"] > 0)
            assert state["last_event"]["action"] == "cut"
            call("lab_action", action="undo")
            measured(lambda s: s["broken"] == 0 and s["fallen"] == 0)
            def hand_action(action, **kwargs):
                sent = call("lab_action", action=action, **kwargs)
                assert sent["ok"]
                return sent["queued"]

            def completed(seq, status="done"):
                state = wait_for(read, lambda s: s["ack"] >= seq)
                assert state["receipt"]["status"] == status
                return state

            call("stage_show", scene="bridge", params={"paused": True})
            measured(lambda s: s.get("cargo") == 3 and s["paused"])
            page.mouse.move(x - 120 * scale, y - 96 * scale)
            wait_for(read, lambda s: s["view"]["user"]["hover"] == "crate_1")
            page.mouse.down()
            wait_for(read, lambda s: s["view"]["user"]["holding"] == "crate_1")
            assert not call("lab_action", action="grab", target="crate_1")["ok"]
            seq = hand_action("place", target="crate_3", x=212, y=-40)
            state = wait_for(read, lambda s: s["view"]["eris"]["holding"] == "crate_3")
            assert state["ack"] < seq and state["view"]["user"]["holding"] == "crate_1"
            page.mouse.move(x - 188 * scale, y - 80 * scale)
            state = completed(seq)
            assert state["view"]["objects"]["crate_3"] == [212, -40]
            assert state["view"]["objects"]["crate_1"] == [-188, -80]
            page.mouse.up()
            wait_for(read, lambda s: s["last_event"]["action"] == "drag")
            completed(hand_action("grab", target="crate_2"))
            completed(hand_action("move", x=45, y=-120))
            assert read()["view"]["eris"]["holding"] == "crate_2"
            page.mouse.move(x + 45 * scale, y - 120 * scale)
            page.mouse.down()
            state = wait_for(read, lambda s: s["view"]["user"]["holding"] == "crate_2")
            assert state["view"]["eris"]["holding"] is None and state["last_event"]["action"] == "takeover"
            page.mouse.up()
            wait_for(read, lambda s: not s["view"]["user"]["holding"])
            seq = hand_action("place", target="crate_1", x=112, y=0)
            wait_for(read, lambda s: s["view"]["eris"]["holding"] == "crate_1")
            page.click('[data-action="cut"]')
            assert completed(seq, "changed")["view"]["eris"]["holding"] is None
            assert "joint_8" not in wait_for(read, lambda s: s["sample"]["broken"] == 1)["view"]["objects"]
            completed(hand_action("point", target="joint_8"), "missing")
            completed(hand_action("cut", target="joint_2"))
            assert read()["sample"]["broken"] == 2
            call("stage_show", scene="collision")
            measured(lambda s: s.get("mass_a") == 1)
            completed(hand_action("grab", target="car_a"))
            completed(hand_action("move", x=-140))
            completed(hand_action("release"))
            assert read()["view"]["objects"]["car_a"] == [-140, 0]
            launched = completed(hand_action("launch"))
            assert launched["view"]["objects"]["car_a"][0] >= -140
            call("stage_show", scene="orbit", params={"paused": True})
            measured(lambda s: s.get("gravity"))
            completed(hand_action("point", target="planet"))
            assert read()["view"]["eris"]["hover"] == "planet"
            completed(hand_action("place", target="satellite", x=-115, y=-45))
            assert read()["view"]["objects"]["satellite"] == [-115, -45]
            hand_action("grab", target="satellite")
            completed(hand_action("cancel"), "cancelled")
            assert not read()["view"]["eris"]["holding"]
            page.click('[data-scene="pendulum"]')
            wait_for(read, lambda s: not s)
            page.click('[data-tab="pdf"]')
            page.click('[data-tab="lab"]')
            wait_for(read, lambda s: s.get("scene") == "orbit" and s.get("sample"))
            assert page.is_visible("#focusAskInput")
            call("stage_show", scene="bridge", params={"mode": "versus"})
            measured(lambda s: s.get("defend"))
            assert call("lab_action", action="cut")["error"] == "overload_only"
            page.click('[data-action="heavy_drop"]')
            state = measured(lambda s: s["saves"] >= 1)
            assert state["reflex"]["status"] == "done" and not state["ack"]
            assert state["sample"]["weights"][-1] == 3
            completed(hand_action("standby"))
            measured(lambda s: not s["defend"])
            page.select_option('#labTools select', "experiment")
            measured(lambda s: s["mode"] == "experiment")
            page.click('[data-action="heavy_drop"]')
            state = measured(lambda s: s["broken"] == 1)
            assert state["sample"]["cause"] == "overload"
            completed(hand_action("repair"))
            measured(lambda s: not s["broken"] and s["cargo"] == 3)
            # Same positions and fixed time steps, only reinforcement changes.
            comparison = page.evaluate("""() => [false,true].map(brace => {
                const engine = Matter.Engine.create();
                const deck = createBridge(engine,null,null,'challenge');
                function tick(n) {
                    for(let i=0;i<n;i++){ Matter.Engine.update(engine,1000/120); deck.tick(); }
                }
                tick(420);
                for(let i=0;i<7;i++) deck.drop();
                tick(118);
                if(brace) deck.command('brace');
                tick(1575);
                return deck.sample();
            })""")
            assert comparison[0]["fallen"] == 10 and comparison[0]["result"] == "failed"
            assert comparison[1]["result"] == "success" and comparison[1]["stable_ms"] == 3000
            call("stage_show", scene="wrecking_ball")
            measured(lambda s: s.get("parked"))
            completed(hand_action("swing"))
            measured(lambda s: s["hits"] == 1 and s["displaced"] >= 12 and s["settled"])
            completed(hand_action("undo"))
            measured(lambda s: s["parked"] and not s["hits"])
            assert not errors
        finally:
            browser.close()
            mcp.close()
