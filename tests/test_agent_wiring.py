"""Tests for uAgent startup wiring and background scheduler lifecycle."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

from core import scheduler as scheduler_module  # noqa: E402


def test_agent_module_wires_scheduler_and_ping(tmp_path):
    env = {
        **os.environ,
        "AGENT_SEED": "test-seed-for-import-only",
        "SIGNALPING_DB_PATH": str(tmp_path / "agent_test.db"),
        "PYTHONPATH": str(ROOT),
    }
    script = r"""
import asyncio, logging, types
# Python 3.15: get_event_loop() no longer auto-creates a loop in the main
# thread; uAgents grabs one at Agent() construction, so set one up first.
_loop = asyncio.new_event_loop()
asyncio.set_event_loop(_loop)
import agent as agent_mod
from uagents_core.contrib.protocols.chat import ChatMessage

assert agent_mod.agent._on_startup, "startup handler missing"
assert agent_mod.agent._on_shutdown, "shutdown handler missing"
digest = ChatMessage.build_schema_digest(ChatMessage)
handlers = {**agent_mod.agent._signed_message_handlers, **agent_mod.agent._unsigned_message_handlers}
assert digest in handlers, "ChatMessage handler missing"

calls = []
agent_mod.start_scheduler = lambda: calls.append("start")
agent_mod.stop_scheduler = lambda: calls.append("stop")
ctx = types.SimpleNamespace(logger=logging.getLogger("t"))
async def _drive():
    await agent_mod.on_startup(ctx)
    await agent_mod.on_shutdown(ctx)
asyncio.run(_drive())
assert calls == ["start", "stop"], calls

from core import scheduler as sched
sched.collect_keyword = lambda kw: None
assert agent_mod.chat_service.handle("test-sender", "ping") == "pong"
print("AGENT_WIRING_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "AGENT_WIRING_OK" in proc.stdout


def test_start_scheduler_idempotent_and_stoppable(monkeypatch):
    # Prevent the immediate startup collection job from hitting the network.
    calls = []
    monkeypatch.setattr(scheduler_module, "run_collection_cycle", lambda: calls.append("cycle"))
    scheduler_module.stop_scheduler()  # clean slate
    s1 = scheduler_module.start_scheduler()
    try:
        assert s1.running
        job_ids = {job.id for job in s1.get_jobs()}
        assert "collect_all" in job_ids
        # the one-shot startup job fires immediately (then removes itself)
        deadline = time.time() + 5
        while not calls and time.time() < deadline:
            time.sleep(0.05)
        assert calls, "startup collection job did not run"
        s2 = scheduler_module.start_scheduler()
        assert s2 is s1
    finally:
        scheduler_module.stop_scheduler()
    assert scheduler_module._scheduler is None
