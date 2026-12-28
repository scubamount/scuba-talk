"""The command with a stand-in for the model and one for afplay."""
import io
import shutil
import sys
import wave

import pytest
from conftest import Voice, command, tone

from scuba_talk import cli, engine


@pytest.fixture
def run(monkeypatch, quiet, tmp_path):
    """run("say", "Hi.") -> the voice that spoke, and the names it was asked for."""
    voice = Voice(lambda text: [tone(0.3), tone(0.2)])
    voice.names = []
    monkeypatch.setattr(engine, "load", lambda name: voice.names.append(name) or voice)
    monkeypatch.chdir(tmp_path)

    def start(*args):
        monkeypatch.setattr("sys.argv", ["scuba-talk", *args])
        cli.main()
        return voice
    return start


def seconds(path):
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def test_say_plays_the_text(run, tmp_path, monkeypatch):
    voice = run("say", "Hi.")
    assert (voice.texts, voice.names) == (["Hi."], ["Easton"]) and seconds(tmp_path / "played.wav") == 0.5
    monkeypatch.setattr(sys, "stdin", io.StringIO("From a pipe.\n"))
    assert run("say", "-").texts[-1] == "From a pipe.\n"
    assert run("say", "Without", "quotes.").texts[-1] == "Without quotes."


@pytest.mark.parametrize("name, first_bytes", [
    ("a.wav", b"RIFF"), ("a.pcm", b"\x00\x00"), ("a.MP3", (b"ID3", b"\xff")), ("a.opus", b"OggS"), ("a.flac", b"fLaC")])
def test_say_writes_a_file_and_plays_nothing(run, tmp_path, name, first_bytes):
    if name[2:].lower() not in ("wav", "pcm") and not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    run("say", "Hi.", "--out", name)
    assert (tmp_path / name).read_bytes().startswith(first_bytes) and not (tmp_path / "played.wav").exists()


def test_empty_output_path_never_plays_the_text(run, tmp_path):
    with pytest.raises(SystemExit, match="must end with"):
        run("say", "Hi.", "--out", "")
    assert not (tmp_path / "played.wav").exists()


def test_a_file_that_can_not_be_made_is_an_error_before_the_work(run, monkeypatch):
    with pytest.raises(SystemExit, match=r"must end with \.wav, \.pcm"):
        run("say", "Hi.", "--out", "a.ogg")
    monkeypatch.setattr("scuba_talk.audio.has_ffmpeg", lambda: False)
    with pytest.raises(SystemExit, match="needs ffmpeg"):
        run("say", "Hi.", "--out", "a.mp3")
    with pytest.raises(SystemExit, match="No such file"):
        run("say", "Hi.", "--out", "no/such/folder.wav")


@pytest.mark.parametrize("name, value", [
    ("SCUBA_TALK_PORT", "abc"), ("SCUBA_TALK_PORT", "65536"),
    ("SCUBA_TALK_IDLE_TIMEOUT", "never"), ("SCUBA_TALK_IDLE_TIMEOUT", "0")])
def test_a_setting_that_can_not_work_is_one_plain_line(name, value):
    r = command("doctor", **{"SCUBA_TALK_PORT": "0", name: value})
    assert r.returncode == 1 and r.stderr.count("\n") == 1 and name in r.stderr


def test_voices_lists_them_or_plays_one(run, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(engine, "voices", lambda: {"Zoey": "Playful.", "Easton": "Calm."})
    run("voices")
    assert [line.split() for line in capsys.readouterr().out.splitlines()] == [["Zoey", "Playful."], ["Easton", "Calm."]]
    assert run("voices", "The", "Snow", "Queen").names == ["The Snow Queen"] and (tmp_path / "played.wav").exists()
