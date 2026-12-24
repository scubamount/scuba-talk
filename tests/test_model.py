"""The real model speaks. The first run loads it, 65 MB. You hear nothing: a stand-in takes the place of afplay.

These tests check that there is sound, that its length fits the text and that the voice stays the same. Nothing
here compares the spoken words with the text.
"""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np
import pytest
from conftest import COMMAND, ROOT, ask, command, health, wait_for

pytestmark = pytest.mark.model

LINE = "The water is clear this morning and the wind is low."
LONG = " ".join([LINE, "Please put the blue box on the table next to the door.", "Seven boats left the harbour before noon."] * 27)

NO_NETWORK = "(version 1)(allow default)(deny network*)"
ONLY_ANSWERS = NO_NETWORK + '(allow network-bind network-inbound (local ip "localhost:*"))'


@contextlib.contextmanager
def running(*before, **settings):
    """The port and the process id of a real server process."""
    p = subprocess.Popen([*before, COMMAND, "serve"], env={**os.environ, "SCUBA_TALK_PORT": "0", **settings},
                         stdout=subprocess.PIPE, text=True)
    try:
        yield int(re.search(r"127\.0\.0\.1:(\d+)", p.stdout.readline())[1]), p.pid
    finally:
        p.terminate()
        p.wait()


@pytest.fixture(scope="module")
def port():
    with running() as (port, _):
        yield port


def check(pcm: bytes, text: str) -> None:
    """It is not silent, and its length fits: English sentences take 0.8 s and 48 ms for each character."""
    x = np.frombuffer(pcm, "<i2") / 32767
    assert np.sqrt((x ** 2).mean()) > 0.02 and np.abs(x).max() > 0.1
    assert len(x) / 24000 == pytest.approx(0.8 + 0.048 * len(text), rel=0.25)


def decoded(sound: bytes) -> bytes:
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "s16le", "-ar", "24000", "-ac", "1", "pipe:1"],
                          input=sound, capture_output=True, check=True).stdout


@pytest.mark.parametrize("fmt", ["wav", "pcm", "mp3", "opus", "aac", "flac"])
def test_every_format_has_sound_that_fits_the_text(port, fmt):
    if fmt not in ("wav", "pcm") and not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    sound = ask(port, {"input": LINE, "response_format": fmt}).read()
    check({"wav": lambda s: s[44:], "pcm": lambda s: s}.get(fmt, decoded)(sound), LINE)


def test_a_request_can_not_change_the_voice(port, tmp_path):
    """The same text gives the same sound, whatever else the request wishes. Only the setting changes it."""
    def sound(**wish):
        return np.frombuffer(ask(port, {"input": LINE, "response_format": "pcm", **wish}).read(), "<i2").astype(int)
    easton = sound()
    for wish in ({"voice": "Zoey"}, {"voice": "alloy", "model": "tts-1-hd"}, {"instructions": "Speak like a child."}):
        assert np.abs(sound(**wish) - easton).max() <= 2  # they differ by rounding
    assert command("say", LINE, "--out", str(tmp_path / "zoey.pcm"), SCUBA_TALK_VOICE="zoey").returncode == 0
    zoey = (tmp_path / "zoey.pcm").read_bytes()
    check(zoey, LINE)
    assert len(zoey) / 2 != len(easton)


def test_the_first_sound_of_a_long_text_comes_early(port):
    assert 3900 < len(LONG) <= 4096
    start = time.perf_counter()
    r = ask(port, {"input": LONG, "response_format": "pcm"})
    beginning = r.read(4800)
    first = time.perf_counter() - start
    pcm = beginning + r.read()
    assert first < (time.perf_counter() - start) / 4
    check(pcm, LONG)


@pytest.mark.parametrize("fmt", ["pcm", "wav"])
def test_when_the_client_leaves_the_work_stops_and_the_next_one_is_served(fmt):
    with running() as (port, pid):
        ask(port, {"input": LINE, "response_format": "pcm"}).read()
        busy = "import sys; sys.path.insert(0, sys.argv[1]); from conftest import ask; r = ask(*eval(sys.argv[2])); r.read(9600)"
        client = subprocess.Popen([sys.executable, "-c", busy + "; input()", str(ROOT / "tests"),
                                   repr((port, {"input": LONG, "response_format": fmt}))], stdin=subprocess.PIPE)
        wait_for(lambda: health(port)["speaking"] == 1)
        client.kill()
        client.wait()
        wait_for(lambda: health(port)["speaking"] == 0)

        def used():
            return subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout
        before = used()
        time.sleep(0.5)
        assert used() == before  # no work goes on
        check(ask(port, {"input": LINE, "response_format": "pcm"}).read(), LINE)


@pytest.mark.skipif(sys.platform != "darwin", reason="needs sandbox-exec of macOS")
def test_nothing_uses_the_network_once_the_model_is_here(port, tmp_path):
    """`port` has loaded the model. In both sandboxes a connection to another computer fails at once."""
    out = str(tmp_path / "a.pcm")
    subprocess.run(["sandbox-exec", "-p", NO_NETWORK, COMMAND, "say", LINE, "--out", out], check=True)
    check((tmp_path / "a.pcm").read_bytes(), LINE)
    with running("sandbox-exec", "-p", ONLY_ANSWERS) as (closed, _):
        check(ask(closed, {"input": LINE, "response_format": "pcm"}).read(), LINE)
    connect = "import socket; socket.create_connection(('192.0.2.1', 443), 5)"
    for profile in (NO_NETWORK, ONLY_ANSWERS):
        r = subprocess.run(["sandbox-exec", "-p", profile, sys.executable, "-c", connect], capture_output=True, text=True)
        assert "Operation not permitted" in r.stderr


def test_a_name_that_is_no_english_voice_stops_the_start_and_shows_the_names(port):
    r = command("serve", SCUBA_TALK_VOICE="Nele", SCUBA_TALK_PORT="0")  # a German voice
    assert r.returncode == 1 and r.stderr.startswith("There is no English voice 'Nele'.")
    names = command("voices").stdout.splitlines()
    assert len(names) == 42 and all(line[:27].strip() in r.stderr and line[27:].strip() for line in names)


def test_the_hooks_in_the_readme_speak(port, quiet, tmp_path):
    """Runs the commands from the example for Claude Code with the input that its documentation shows."""
    example = re.search(r"```json\n(\{\s+\"hooks\".*?)```", (ROOT / "README.md").read_text(), re.S)[1]
    inputs = {"Stop": {"hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": "I've completed it."},
              "Notification": {"hook_event_name": "Notification", "message": "Claude needs your permission",
                               "notification_type": "permission_prompt"}}
    said = {"Stop": "The work is done.", "Notification": "Claude needs your permission"}
    hooks = json.loads(example)["hooks"]
    assert set(hooks) == set(inputs)
    for event, groups in hooks.items():
        for hook in groups[0]["hooks"]:
            r = subprocess.run(["sh", "-c", hook["command"]], input=json.dumps({"session_id": "abc123", **inputs[event]}),
                               capture_output=True, text=True)
            assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
            check((tmp_path / "played.wav").read_bytes()[44:], said[event])


def test_the_measuring_script_runs(port):
    r = subprocess.run([sys.executable, ROOT / "scripts/measure.py", "--rounds", "1"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert len(re.findall(r"^(?:cold|warm|say), .* \d+\.\d{3} s", r.stdout, re.M)) == 4 and "MB" in r.stdout
