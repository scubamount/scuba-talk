"""Which files are loaded, from where and when. Nothing here needs the network or the model."""
import contextlib
import http.server
import json
import os
import re
import signal
import subprocess
import threading
import time

import pytest
from conftest import COMMAND, command

from scuba_talk import engine


def test_the_network_is_used_only_when_a_file_is_missing(capsys):
    tried = []

    def read(here):
        tried.append(os.environ["HF_HUB_OFFLINE"])
        if not here and tried[-1] == "1":
            raise LookupError("not in the cache")
        return "voice"
    assert engine._from_disk(lambda: read(True)) == "voice"
    assert tried == ["1"] and capsys.readouterr().err == ""
    assert engine._from_disk(lambda: read(False)) == "voice"
    assert tried == ["1", "1", "0"] and os.environ["HF_HUB_OFFLINE"] == "1"
    assert capsys.readouterr().err.count("\n") == 1  # one plain line
    with pytest.raises(engine.NoVoice, match="not on this Mac"):
        engine._from_disk(lambda: read(False), online=False)
    assert tried[3:] == ["1"]


def test_somebody_who_forbids_the_network_gets_no_download(tmp_path):
    r = command("say", "Hi.", HF_HOME=str(tmp_path), HF_HUB_OFFLINE="1")
    assert r.returncode == 1 and r.stderr.startswith("Files of the voice are not on this Mac.")


def test_a_damaged_file_is_named_with_the_folders_to_delete(tmp_path):
    folder, commit = "models--gradium--phonon-voices", engine.VOICES.split("@")[1]
    catalog = tmp_path / "hub" / folder / "snapshots" / commit / "voices.jsonl"
    catalog.parent.mkdir(parents=True)
    catalog.write_bytes(bytes(100))
    r = command("say", "Hi.", HF_HOME=str(tmp_path))
    assert r.returncode == 1 and r.stderr.count("\n") == 1 and re.search(f"Delete .*{folder}", r.stderr)
    r = command("doctor", HF_HOME=str(tmp_path), HOME=str(tmp_path), SCUBA_TALK_PORT="0")
    assert re.search(f"^FAIL +voice .*Delete .*{folder}", r.stdout, re.M)


@contextlib.contextmanager
def hub(answer):
    """The settings that put this process in the place of huggingface.co. `answer` handles each request."""
    class Hub(http.server.BaseHTTPRequestHandler):
        do_GET = do_HEAD = answer

        def log_message(self, *args):
            pass
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hub) as s:
        threading.Thread(target=s.serve_forever, daemon=True).start()
        yield {"HF_ENDPOINT": f"http://127.0.0.1:{s.server_address[1]}", "HF_TOKEN": "a-token"}
        s.shutdown()


def test_the_download_asks_for_one_commit_and_sends_no_token(tmp_path):
    asked = []

    def answer(request):
        asked.append((request.command, request.path, {name.lower() for name in request.headers}))
        line = json.dumps({"name": "Easton", "language": "en", "description": "A test.", "filename": "a"}).encode()
        request.send_response(200)
        request.send_header("ETag", '"1"')
        request.send_header("X-Repo-Commit", engine.VOICES.split("@")[1])
        request.send_header("Content-Length", str(len(line)))
        request.end_headers()
        request.wfile.write(line if request.command == "GET" else b"")
    with hub(answer) as settings:
        first, second = (command("voices", HF_HOME=str(tmp_path), **settings) for _ in "12")
    assert first.stdout == second.stdout and first.stdout.split() == ["Easton", "A", "test."]
    path = f"/gradium/phonon-voices/resolve/{engine.VOICES.split('@')[1]}/voices.jsonl"
    assert [a[:2] for a in asked] == [("HEAD", path), ("GET", path)]  # and nothing for the second command
    assert all("authorization" not in headers for _, _, headers in asked)


def test_ctrl_c_ends_a_download_that_does_not_go_on(tmp_path):
    over = threading.Event()
    with hub(lambda request: over.wait(20)) as settings:
        p = subprocess.Popen([COMMAND, "voices"], env={**os.environ, "HF_HOME": str(tmp_path), **settings},
                             stderr=subprocess.PIPE, text=True)
        assert p.stderr.readline().startswith("Loading what is missing")
        time.sleep(0.3)
        p.send_signal(signal.SIGINT)
        assert p.wait(5) == -signal.SIGINT
        over.set()


def test_without_a_network_the_message_says_so(tmp_path):
    r = command("say", "Hi.", HF_HOME=str(tmp_path), HF_ENDPOINT="http://127.0.0.1:9")
    assert r.returncode == 1 and "the first start needs a network" in r.stderr and "HF_TOKEN" not in r.stderr
