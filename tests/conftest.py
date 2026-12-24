"""What the tests share: a stand-in for the model, a server in this process, and a stand-in for afplay."""
import contextlib
import http.client
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import numpy as np
import pytest

for name in ("VOICE", "PORT", "IDLE_TIMEOUT", "LABEL"):  # the settings of your shell do not reach the tests
    os.environ.pop(f"SCUBA_TALK_{name}", None)

from scuba_talk import config as cfg  # noqa: E402
from scuba_talk import server  # noqa: E402

ROOT = pathlib.Path(__file__).parents[1]
COMMAND = str(pathlib.Path(sys.executable).with_name("scuba-talk"))
JSON = {"Content-Type": "application/json"}


def tone(seconds=0.5, hz=130.0):
    return (0.3 * np.sin(2 * np.pi * hz * np.arange(int(24000 * seconds)) / 24000)).astype(np.float32)


class Voice:
    """Has the part of ptts.TTS that Scuba Talk uses: stream(text). `speak` makes the pieces of sound."""

    def __init__(self, speak=lambda text: [tone()]):
        self.speak, self.texts, self.open, self.most, self.lock = speak, [], 0, 0, threading.Lock()

    @contextlib.contextmanager
    def stream(self, text):
        self.texts.append(text)
        with self.lock:
            self.open += 1
            self.most = max(self.most, self.open)
        try:
            yield iter(self.speak(text))
        finally:
            with self.lock:
                self.open -= 1


@pytest.fixture(autouse=True)
def may_load(monkeypatch):
    """The engine changes this variable for its process. The next test starts without that."""
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")


@pytest.fixture
def serve(monkeypatch):
    """serve(voice) -> the port of a server in this process. It ends with the test."""
    monkeypatch.setattr(cfg, "PORT", 0)
    monkeypatch.setattr(server.Server, "timeout", 0.02)
    threads = []

    def start(voice, problem=""):
        s = server.Server(voice, problem)
        start.thread = threading.Thread(target=s.serve_until_idle, daemon=True)
        start.thread.start()
        threads.append(start.thread)
        return s.server_address[1]
    yield start
    monkeypatch.setattr(cfg, "IDLE_TIMEOUT", 0)
    for t in threads:
        t.join(5)
        assert not t.is_alive()


def ask(port, body=None, method="POST", path="/v1/audio/speech", headers=JSON):
    """Sends one request and returns the answer with its first piece not read yet."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request(method, path, body if isinstance(body, str) else json.dumps(body), headers)
    r = c.getresponse()
    r.connection = c
    return r


def health(port):
    return json.load(ask(port, "", "GET", "/health"))


def wait_for(what, seconds=10):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.01)


@pytest.fixture
def quiet(tmp_path, monkeypatch):
    """Puts scuba-talk on the PATH, and an afplay that makes no sound and keeps the file as tmp_path/played.wav."""
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "afplay").write_text(f'#!/bin/sh\ncp "$1" "{tmp_path}/played.wav"\n')
    (tools / "afplay").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{pathlib.Path(COMMAND).parent}:{os.environ['PATH']}")


def command(*args, **settings):
    """Runs scuba-talk as a process of its own."""
    return subprocess.run([COMMAND, *args], env={**os.environ, **settings}, capture_output=True, text=True)
