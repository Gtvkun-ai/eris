# -*- coding: utf-8 -*-
"""Auto-sync local Gemini credentials to VN VPS (vps.mahira.top) whenever updated.

Usage:
  python tools/sync_gemini_cookies_to_vps.py --once          # Sync once immediately
  python tools/sync_gemini_cookies_to_vps.py --once --ping   # Sync once + send 'Xin chào' test
  python tools/sync_gemini_cookies_to_vps.py --watch         # Watch & auto-sync on every change
"""
from __future__ import annotations

import argparse
import base64
import json
import time
from pathlib import Path

import paramiko

ROOT = Path(__file__).resolve().parents[1]
VPS_CFG_PATH = ROOT / "config" / "vps.local.json"
CRED_PATH = ROOT / "tools" / "gemini_vision_docker" / "data_cache" / "gemini_credentials.json"


def sync_once(*, ping: bool = False) -> None:
    cfg = json.loads(VPS_CFG_PATH.read_text(encoding="utf-8"))
    vn_host = str(cfg["vps vietnam"]).strip()
    vn_pass = str(cfg["pass geminivn"])
    if not CRED_PATH.is_file():
        raise FileNotFoundError(f"Missing {CRED_PATH}")

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(hostname=vn_host, port=22, username="Administrator", password=vn_pass, timeout=15)
    try:
        sftp = ssh.open_sftp()
        sftp.put(str(CRED_PATH), "C:/gemini_server/data_cache/gemini_credentials.json")
        sftp.close()
        print(f"[Sync] Uploaded gemini_credentials.json ({CRED_PATH.stat().st_size}B) -> {vn_host}", flush=True)

        ps = (
            'Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*gemini_server*uvicorn*" } '
            '| ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\n'
            'Start-Sleep -Seconds 2\n'
            'Start-ScheduledTask -TaskName "ErisGeminiServer"\n'
            'Start-Sleep -Seconds 6\n'
        )
        if ping:
            ps += (
                '$body = [System.Text.Encoding]::UTF8.GetBytes(\'{"model":"gemini-4-hydrogen","messages":[{"role":"user","content":"Xin chào! Trả lời ngắn gọn 1 câu tiếng Việt nhé."}],"stream":false}\')\n'
                '$r = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/chat/completions" -ContentType "application/json; charset=utf-8" -Body $body -TimeoutSec 25\n'
                'Write-Output ("GEMINI_REPLY: " + $r.choices[0].message.content)\n'
            )
        enc = base64.b64encode(ps.encode("utf-16le")).decode("ascii")
        _, stdout, _ = ssh.exec_command(f"powershell -NoProfile -EncodedCommand {enc}", timeout=60)
        out = stdout.read().decode("utf-8", errors="replace").strip()
        if out:
            print(out, flush=True)
    finally:
        ssh.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--ping", action="store_true")
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()

    if args.once or not args.watch:
        sync_once(ping=args.ping)
        return

    last_mtime = 0.0
    print(f"[Sync] Watching {CRED_PATH} for changes (Ctrl+C to stop)...", flush=True)
    while True:
        try:
            if CRED_PATH.is_file():
                mt = CRED_PATH.stat().st_mtime
                if mt != last_mtime:
                    last_mtime = mt
                    sync_once(ping=False)
        except Exception as exc:
            print(f"[Sync][WARN] {exc}", flush=True)
        time.sleep(15)


if __name__ == "__main__":
    main()
