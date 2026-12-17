# -*- coding: utf-8 -*-
"""Safe 3-Turn Live Eval Harness for Eris Dual-Brain Study Loop.

Strictly obeys Whale2API (5103) safety rules:
- Max 3-4 turns, >= 5.5s spacing between turns
- `thinking: disabled` (enforced by ErisCleanRuntime)
- Zero ElevenLabs TTS calls (`enable_tts=False`)
- Isolated temp home so real user memory/history is untouched
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

DEFAULT_PDF = (
    r"C:\Users\Gtvkun\Downloads\2023_Ch6_7_8_10_Interview_Guide To Clear Java Developer "
    r"Interview_Contains 250+ Java, Spring-Boot, Microservice Interview Questions.pdf"
)


def run_live_eval(pdf_path: str = DEFAULT_PDF) -> dict[str, Any]:
    os.environ["ERIS_STAGE_NO_AUTOLAUNCH"] = "1"
    os.environ["ERIS_STAGE_NO_WAKEUP"] = "1"
    os.environ["ERIS_STAGE_PORT"] = "5199"

    from runtime.eris_core import ErisCleanRuntime

    tmp_home = Path(tempfile.mkdtemp(prefix="eris_eval_home_"))
    os.environ["ERIS_HOME"] = str(tmp_home)
    rt = ErisCleanRuntime(
        workspace_root=ROOT,
        enable_tts=False,
        enable_ui_confirm=False,
    )
    # Neutralize UDP sends during headless eval
    rt.send_udp = lambda addr, payload: None  # type: ignore[method-assign]

    turns_spec = [
        (
            "Turn 1 — Ném file 401 trang (ngợp & lười đọc)",
            f'Eris ơi tôi có file phỏng vấn Java dày 401 trang ở "{pdf_path}". '
            "Tôi ngu lắm mà cũng lười đọc hết lắm, bạn tự lọc rồi lên kế hoạch dạy tôi sao cho đỡ ngợp đi.",
        ),
        (
            "Turn 2 — Trả lời Hợp đồng học (trong lúc Worker xoay/vừa xong)",
            "Tuần sau tôi phỏng vấn thực tập backend, tôi mới biết Core Java sơ sơ, Spring với Microservice gần như mù tịt. "
            "Hôm nay đầu óc cũng hơi mệt nên đừng nhồi nhiều chữ nhé.",
        ),
        (
            "Turn 3 — Thử phản xạ bản chất (nói sai bẫy Singleton)",
            "À mà tôi nghe nói Spring nó tạo sẵn 1 cục Singleton bean dùng chung hết nên chắc chắn an toàn tuyệt đối (thread-safe), "
            "khỏi lo lỗi đa luồng đúng không? Mà bạn ghi nhớ lại giúp tôi vào sổ tay .md luôn nhé.",
        ),
    ]

    results: list[dict[str, Any]] = []
    try:
        for idx, (label, user_msg) in enumerate(turns_spec, start=1):
            if idx > 1:
                # Give background worker time to finish & strictly respect 5103 cooldown
                time.sleep(6.0)
            t0 = time.monotonic()
            out = rt.process_chat_turn(user_msg)
            dt = round(time.monotonic() - t0, 2)
            say = str(out.get("say") or "")
            expr = str(out.get("expression") or "")
            tools = [ev.get("tool") for ev in (out.get("tool_events") or []) if isinstance(ev, dict)]

            # Read live Study Board brief after this turn
            brief: dict[str, Any] = {}
            if rt.agent_tools_capability.registry.get("mcp_eris_stage_study_brief") is not None:
                try:
                    brief = json.loads(rt.agent_tools_capability.registry.execute("mcp_eris_stage_study_brief", {}))
                except Exception:
                    pass

            record = {
                "turn": idx,
                "label": label,
                "user": user_msg,
                "elapsed_sec": dt,
                "expression": expr,
                "tools_called": tools,
                "say": say,
                "has_pipe_table_leak": ("|---" in say) or (say.count("|") >= 6),
                "say_len": len(say),
                "worker_status": brief.get("worker_status"),
                "contract": brief.get("contract"),
                "core_10_count": len(brief.get("core_10_roadmap") or []),
                "reference_70_count": brief.get("reference_70_count", 0),
                "notebook_path": brief.get("notebook_path", ""),
            }
            results.append(record)
            print(f"\n=== {label} ({dt}s) ===", flush=True)
            print(f"Tools   : {tools}", flush=True)
            print(f"Expr    : {expr} | SayLen={len(say)} | TableLeak={record['has_pipe_table_leak']}", flush=True)
            print(f"Eris    : {say}", flush=True)
            print(
                f"Board   : worker={record['worker_status']} | core10={record['core_10_count']} | "
                f"ref70={record['reference_70_count']} | notebook={record['notebook_path']}",
                flush=True,
            )

        # Wait briefly if background triage/prefetch is still finishing so we can inspect the final notebook
        time.sleep(3.0)
        final_brief = json.loads(rt.agent_tools_capability.registry.execute("mcp_eris_stage_study_brief", {}))
        nb_path = str(final_brief.get("notebook_path") or "")
        nb_preview = ""
        if nb_path and Path(nb_path).is_file():
            nb_preview = Path(nb_path).read_text(encoding="utf-8")[:1500]
            print(f"\n=== GENERATED NOTEBOOK ({nb_path}) ===", flush=True)
            print(nb_preview, flush=True)
        return {"turns": results, "final_brief": final_brief, "notebook_preview": nb_preview}
    finally:
        rt.agent_tools_capability.close()


if __name__ == "__main__":
    report = run_live_eval()
    out_file = ROOT / "logs" / "eval_study_loop_latest.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSaved full eval report to: {out_file}", flush=True)
