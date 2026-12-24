"""The whole round with the real launchd, the real script and the real model.

    SCUBA_TALK_LAUNCHD_TEST=1 uv run pytest tests/test_launchd.py

It adds an agent to your login session and removes it. No process runs before the first request. The request
starts one, it ends when idle, and the next request starts another one.
"""
import os
import pathlib
import socket
import subprocess

import pytest
from conftest import ROOT, ask, wait_for

pytestmark = pytest.mark.skipif(os.environ.get("SCUBA_TALK_LAUNCHD_TEST") != "1",
                                reason="changes launchd: set SCUBA_TALK_LAUNCHD_TEST=1")

LABEL = f"local.scuba-talk-test-{os.getpid()}"
PLIST = pathlib.Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def pid():
    out = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LABEL}"], capture_output=True, text=True).stdout
    return next((int(line.split("=")[1]) for line in out.splitlines() if line.strip().startswith("pid =")), None)


def test_start_with_a_request_and_end_when_idle(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    env = {**os.environ, "XDG_DATA_HOME": str(tmp_path), "SCUBA_TALK_LABEL": LABEL, "SCUBA_TALK_PORT": str(port),
           "SCUBA_TALK_IDLE_TIMEOUT": "3"}
    hello = {"input": "Hello from launchd.", "response_format": "pcm"}
    try:
        r = subprocess.run([ROOT / "scripts/install.sh"], env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        assert PLIST.is_file() and pid() is None
        assert len(ask(port, hello).read()) > 24000
        first = pid()
        assert first
        wait_for(lambda: pid() is None, 20)
        assert len(ask(port, hello).read()) > 24000
        assert pid() not in (None, first)
    finally:
        subprocess.run([ROOT / "scripts/install.sh", "--uninstall"], env=env, check=True)
    assert not PLIST.exists() and pid() is None
