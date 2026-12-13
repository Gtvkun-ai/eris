# -*- coding: utf-8 -*-
"""Contract tests for the default eris_witch Live2D model integration."""

from __future__ import annotations

import json
from pathlib import Path

from live2d_body.asset_playback import NativeAssetPlayback
from live2d_body.config import Live2DBodyConfig
from live2d_body.gaze import GazeController
from live2d_body.parameter_profile import INFJ_PARAMETER_PROFILE


def _witch_model_path() -> Path:
    return (
        Path(__file__).resolve().parents[1]
        / "src"
        / "assets"
        / "live2d"
        / "eris_witch"
        / "eris_witch.model3.json"
    )


def test_eris_witch_bundle_references_and_groups() -> None:
    model_path = _witch_model_path()
    assert model_path.is_file()
    payload = json.loads(model_path.read_text(encoding="utf-8"))
    refs = payload["FileReferences"]
    referenced = [refs["Moc"], *refs["Textures"], refs["Physics"], refs["DisplayInfo"]]
    assert all((model_path.parent / rel).is_file() for rel in referenced)

    groups = {item["Name"]: item["Ids"] for item in payload["Groups"]}
    assert groups["EyeBlink"] == ["ParamEyeLOpen", "ParamEyeROpen"]
    assert groups["LipSync"] == ["ParamMouthOpenY"]


def test_eris_witch_exposes_all_eris_expressions_and_motions() -> None:
    model_path = _witch_model_path()
    playback = NativeAssetPlayback(model_path)
    expected_expressions = {
        "calm", "warm", "dry", "curious", "focused", "low", "skeptical",
        "amused", "concerned", "annoyed_soft", "surprised_soft", "teasing",
        "smirk_minor", "smirk_disdain", "blush_affection", "cat_mouth",
        "sad_empathy", "wink_correct", "teehee", "yan_warning",
        "lazy_deadpan", "wink_correct_right", "teehee_right",
    }
    expected_motions = {
        "glance_left", "glance_right", "look_down_soft", "look_up_soft",
        "scan_short", "ponder_left", "ponder_right", "tilt_left",
        "tilt_right", "shake_small", "settle",
    }
    assert expected_expressions <= playback.expressions
    assert expected_motions <= set(playback.motions)


def test_default_live2d_config_points_to_eris_witch(monkeypatch) -> None:
    monkeypatch.delenv("ERIS_LIVE2D_MODEL", raising=False)
    cfg = Live2DBodyConfig.from_env()
    assert cfg.model_path.name == "eris_witch.model3.json"


def test_parameter_profile_and_gaze_support_full_3d_axes() -> None:
    assert INFJ_PARAMETER_PROFILE.sanitize("ParamAngleY", 45.0) == 20.0
    assert INFJ_PARAMETER_PROFILE.sanitize("ParamAngleY", -45.0) == -20.0
    assert INFJ_PARAMETER_PROFILE.sanitize("ParamBodyAngleX", 50.0) == 30.0
    assert INFJ_PARAMETER_PROFILE.sanitize("ParamBodyAngleZ", -25.0) == -10.0
    assert INFJ_PARAMETER_PROFILE.sanitize("Param69", 99.0) == 30.0

    gaze = GazeController(strength_x=0.30, strength_y=0.25)
    sample = gaze.update(
        cursor_screen=(1000.0, 200.0),
        face_screen=(1000.0, 600.0),
        span_x=400.0,
        span_y=300.0,
        dt=1.0,
    )
    assert sample.head_y_degrees > 0.0
