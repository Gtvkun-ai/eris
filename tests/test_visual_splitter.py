# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from runtime.study_orchestrator.visual_splitter import split_visual_blocks


def test_split_collapsed_inline_table_from_real_log() -> None:
    say = (
        'Bảng hả? Được, để tôi kẻ lại cho gọn mà nhìn — phe "siết lại" một cột, phe "bằng chứng" một cột. '
        "| Nguồn | Nói gì | Đáng tin cỡ nào | |---|---|---| "
        "| UChicago Law (9/2026) | Chiến lược giáo dục luật thời AI | Chính sách thật | "
        "| Wharton (2026) | Cấm điện thoại +0,086 SD | Hiệu ứng nhỏ xíu | "
        "Muốn tôi gom thành 2 phe rõ hơn không?"
    )
    ja = "表にまとめたよ。| Nguồn | Nói gì | |---|---| | A | B | 見てみて。"
    res = split_visual_blocks(say, ja)
    assert res.has_visual is True
    assert "|" not in res.spoken_vi
    assert "Muốn tôi gom thành 2 phe rõ hơn không?" in res.spoken_vi
    assert "|" not in res.spoken_ja
    assert "<table>" in res.visual_html
    assert "Wharton (2026)" in res.visual_html


def test_split_fenced_table_and_code_block() -> None:
    say = (
        "Bảng tóm tắt đây, gom 2 phe cho dễ nhìn nha:\n"
        "```\n"
        "| Nguồn | Nói gì |\n"
        "|---|---|\n"
        "| Mueller (2014) | Ghi tay hiểu sâu hơn |\n"
        "| Urry (2021) | Làm lại không tái lập rõ |\n"
        "```\n"
        "Phe siết lại ở trên, phe bằng chứng ở dưới nhé."
    )
    res = split_visual_blocks(say, "表をまとめたよ。")
    assert res.has_visual is True
    assert "```" not in res.spoken_vi
    assert "Mueller" not in res.spoken_vi
    assert "Phe siết lại ở trên" in res.spoken_vi
    assert "<table>" in res.visual_html
    assert "Urry (2021)" in res.visual_html

    code_say = "Đây là đoạn code mẫu:\n```python\ndef period(L, g=9.81):\n    return 2 * 3.14159 * (L / g) ** 0.5\n```\nBạn chạy thử xem sao."
    code_res = split_visual_blocks(code_say, "サンプルコードだよ。")
    assert code_res.has_visual is True
    assert "def period" not in code_res.spoken_vi
    assert "<code>" in code_res.visual_html


def test_plain_text_passes_through_untouched() -> None:
    res = split_visual_blocks("Ừ, chuẩn bị đi. Nãy giờ tôi ngồi chờ được giao việc nè.", "うん、準備して。")
    assert res.has_visual is False
    assert res.spoken_vi == "Ừ, chuẩn bị đi. Nãy giờ tôi ngồi chờ được giao việc nè."
    assert res.spoken_ja == "うん、準備して。"


def test_fast_lead_ja_trimming() -> None:
    from runtime.eris_core import ErisCleanRuntime

    long_ja = "表にまとめたよ。最初の部分は制限派の主張だよ。" + "とても長い補足説明が続いています。" * 10
    trimmed = ErisCleanRuntime._trim_fast_lead_ja(long_ja, max_chars=90)
    assert len(trimmed) <= 90
    assert trimmed.startswith("表にまとめたよ。")
    assert trimmed.endswith("。")
