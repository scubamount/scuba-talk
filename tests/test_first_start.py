"""The first start on a new Mac: it loads the files that SECURITY.md names, and nothing else.

    SCUBA_TALK_FIRST_START_TEST=1 uv run pytest tests/test_first_start.py

It loads 65 MB from Hugging Face into an empty folder, so it runs only when you ask for it.
"""
import hashlib
import os
import re

import pytest
from conftest import ROOT, command

pytestmark = pytest.mark.skipif(os.environ.get("SCUBA_TALK_FIRST_START_TEST") != "1",
                                reason="loads 65 MB: set SCUBA_TALK_FIRST_START_TEST=1")


def test_the_first_start_loads_the_named_files_once(tmp_path):
    named = {(name, int(size.replace(",", "")), sha) for name, size, sha in re.findall(
        r"^\| `(\S+)` \| ([\d,]+) \| `([0-9a-f]{64})` \|", (ROOT / "SECURITY.md").read_text(), re.M)}
    assert len(named) == 6
    first, second = (command("say", "Hello.", "--out", str(tmp_path / "a.wav"), HF_HOME=str(tmp_path / "hf")) for _ in "12")
    assert (first.returncode, second.returncode) == (0, 0)
    assert first.stderr.count("\n") == 1 and "65 MB" in first.stderr and second.stderr == ""
    loaded = set()
    for path in (tmp_path / "hf/hub").glob("*/snapshots/*/**/*"):
        if path.is_file():
            data = path.read_bytes()
            loaded.add((str(path).split("/snapshots/")[1].split("/", 1)[1], len(data), hashlib.sha256(data).hexdigest()))
    assert loaded == named
