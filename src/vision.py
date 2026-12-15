# -*- coding: utf-8 -*-
"""src/vision.py — Clean Entry Point for Eris Unified Runtime."""
from __future__ import annotations

import os
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from runtime.eris_core import ErisCleanRuntime


def main() -> None:
    rt = ErisCleanRuntime(
        workspace_root=SRC_DIR.parent,
        listen_port=int(os.getenv("ERIS_BACKEND_PORT", "4243")),
        godot_port=int(os.getenv("ERIS_BODY_PORT", "4242")),
        live2d_port=int(os.getenv("ERIS_LIVE2D_PORT", "4252")),
    )
    rt.serve_forever()


if __name__ == "__main__":
    main()
