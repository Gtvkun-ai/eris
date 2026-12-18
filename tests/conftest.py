from __future__ import annotations

import asyncio
import inspect
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_stage_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Child MCP servers inherit the test's private notebooks, sessions and logs."""
    monkeypatch.setenv("ERIS_STAGE_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("ERIS_STAGE_TRACE_DIR", raising=False)
    monkeypatch.setenv("ERIS_STAGE_NO_WAKEUP", "1")
    monkeypatch.setenv("ERIS_STAGE_NO_AUTOLAUNCH", "1")
    monkeypatch.setenv("ERIS_STAGE_OFFLINE_WORKER", "1")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "asyncio: run coroutine test in an asyncio event loop")


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> bool | None:
    if inspect.iscoroutinefunction(pyfuncitem.obj):
        sig = inspect.signature(pyfuncitem.obj)
        kwargs = {k: v for k, v in pyfuncitem.funcargs.items() if k in sig.parameters}
        asyncio.run(pyfuncitem.obj(**kwargs))
        return True
    return None
