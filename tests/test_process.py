"""The server as a process of its own, with a stand-in for the model."""
import os
import pathlib
import re
import socket
import subprocess
import sys

import pytest
from conftest import ask, health

CHILD = """
import socket, sys
from scuba_talk import engine, launchd, server  # before conftest, which takes the settings away
sys.path.insert(0, sys.argv[1])
from conftest import Voice
def load(name):
    if name == "Nobody":
        raise engine.NoVoice("There is no English voice 'Nobody'.")
    return Voice()
engine.load = load
if len(sys.argv) > 2:
    launchd.open_socket = lambda: socket.socket(fileno=int(sys.argv[2]))
server.main()
"""


@pytest.fixture
def start():
    """Starts a server that ends after one idle second. None is left when the test is over."""
    started = []

    def run(*args, **settings):
        env = {**os.environ, "SCUBA_TALK_PORT": "0", "SCUBA_TALK_IDLE_TIMEOUT": "1", **settings}
        started.append(subprocess.Popen([sys.executable, "-c", CHILD, str(pathlib.Path(__file__).parent), *args], env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, close_fds=False))
        return started[-1]
    yield run
    for p in started:
        p.kill()
        p.wait()


def test_started_by_hand_it_answers_and_ends_when_idle(start):
    p = start()
    port = int(re.search(r"Easton speaks at http://127.0.0.1:(\d+)/v1", p.stdout.readline())[1])
    assert ask(port, {"input": "Hi.", "response_format": "pcm"}).status == 200
    assert p.wait(20) == 0
    assert p.stdout.read() == "[scuba-talk] ended\n"


def test_a_port_that_is_taken_is_named(start):
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = str(s.getsockname()[1])
        p = start(SCUBA_TALK_PORT=port)
        assert p.wait(20) == 1 and f"Port {port} can not be opened" in p.stdout.read()


def test_an_open_socket_is_served_by_one_process_after_another(start):
    """What launchd does, without launchd: hold the port, and start a process for a connection."""
    with socket.create_server(("127.0.0.1", 0)) as held:
        held.set_inheritable(True)
        port = held.getsockname()[1]
        for _ in range(2):
            p = start(str(held.fileno()), SCUBA_TALK_PORT=str(port))
            assert health(port)["ok"]
            assert p.wait(20) == 0


def test_under_launchd_a_missing_voice_is_an_answer_and_the_process_ends(start):
    with socket.create_server(("127.0.0.1", 0)) as held:
        held.set_inheritable(True)
        p = start(str(held.fileno()), SCUBA_TALK_VOICE="Nobody", SCUBA_TALK_IDLE_TIMEOUT="300")
        r = ask(held.getsockname()[1], {"input": "Hi."})
        assert r.status == 503 and b"no English voice 'Nobody'" in r.read()
        assert p.wait(20) == 0
        assert p.stdout.read() == "[scuba-talk] There is no English voice 'Nobody'.\n[scuba-talk] ended\n"
