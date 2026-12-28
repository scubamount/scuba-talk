"""The server with a stand-in for the model."""

import http.client
import io
import itertools
import shutil
import socket
import struct
import threading
import time
import wave

import numpy as np
import pytest
from conftest import JSON, Voice, ask, health, tone, wait_for

from scuba_talk import audio, doctor, engine, server
from scuba_talk import config as cfg

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def endless(text):
    while True:
        time.sleep(0.002)
        yield tone(0.08)


def test_a_request_can_not_choose_the_voice(serve):
    voice = Voice()
    port = serve(voice)
    for body in (
        {"voice": "alloy"},
        {"voice": {"id": "x"}, "model": "tts-1-hd"},
        {"instructions": "shout"},
        {},
    ):
        assert (
            ask(port, {"input": "Hi.", "response_format": "wav", **body}).status == 200
        )
    assert voice.texts == ["Hi."] * 4  # the text is all that goes to the model


@pytest.mark.parametrize(
    "body, status, words",
    [
        ({}, 400, "input is missing"),
        ({"input": "   "}, 400, "input is missing"),
        ({"input": 5}, 400, "input is missing"),
        ({"input": "x" * 4097}, 413, "limit is 4096"),
        ({"input": "hi", "response_format": "ogg"}, 400, "not one of wav"),
        ({"input": "hi", "response_format": ["wav"]}, 400, "not one of wav"),
        ({"input": "hi", "speed": 5}, 400, "speed must be"),
        ({"input": "hi", "speed": 0}, 400, "speed must be"),
        ({"input": "hi", "speed": "fast"}, 400, "speed must be"),
        ({"input": "hi", "stream_format": "sse"}, 400, "stream_format must be audio"),
        (["hi"], 400, "must be a JSON object"),
        ("{", 400, "must be a JSON object"),
        ("[" * 200_000, 400, "must be a JSON object"),
        ({"input": "x" * 900_000}, 413, "limit is 4096"),
    ],
)
def test_bad_requests_get_openai_errors_and_do_not_reach_the_model(
    serve, body, status, words
):
    voice = Voice()
    r = ask(serve(voice), body)
    assert r.status == status and r.headers["Content-Type"] == "application/json"
    assert words in r.read().decode() and voice.texts == []


def test_other_addresses_and_methods_are_errors_in_the_same_form(serve):
    port = serve(Voice())
    assert (
        ask(port, {"input": "hi"}, path="/v1/audio").status,
        ask(port, "", "GET", "/").status,
    ) == (404, 404)
    r = ask(port, "", "DELETE")
    assert r.status == 501 and b'"error"' in r.read()


def test_a_web_page_can_not_make_the_server_speak(serve):
    voice = Voice()
    port = serve(voice)
    # What a page can send to another address without asking first: plain text, or no type at all.
    assert (
        ask(port, '{"input": "hi"}', headers={"Content-Type": "text/plain"}).status
        == 400
    )
    assert ask(port, '{"input": "hi"}', headers={}).status == 400
    # For JSON the browser asks first. The answer has no permission in it.
    r = ask(port, "", "OPTIONS")
    assert r.status == 501 and "Access-Control-Allow-Origin" not in r.headers
    # A page whose own name points at 127.0.0.1.
    assert (
        ask(
            port, {"input": "hi"}, headers={**JSON, "Host": f"page.example:{port}"}
        ).status
        == 400
    )
    assert voice.texts == []


@pytest.mark.parametrize("fmt", ["pcm", "wav"])
def test_only_the_quiet_lead_is_shortened(serve, fmt):
    quiet = np.full(1920, 0.0001, dtype=np.float32)
    speech = np.concatenate([quiet[:30], tone(0.1), quiet, tone(0.1)])
    voice = Voice(lambda text: [quiet, quiet[:90], speech])
    reply = ask(serve(voice), {"input": "Hi.", "response_format": fmt}).read()
    if fmt == "wav":
        reply = reply[44:]
    assert reply == audio.pcm16(np.concatenate([quiet[:209], speech]))


def test_a_quiet_voice_is_not_lost(serve):
    soft = np.full(1920, 0.0005, dtype=np.float32)
    for count in (1, 6):
        voice = Voice(lambda text: [soft] * count)
        reply = ask(serve(voice), {"input": "Hi.", "response_format": "pcm"}).read()
        assert reply == audio.pcm16(soft) * count


def test_pcm_goes_out_while_it_is_made(serve):
    heard = threading.Event()

    def speak(text):
        yield tone(0.1)
        assert heard.wait(
            10
        )  # the rest is made only after the client has the beginning
        yield tone(0.2)

    r = ask(serve(Voice(speak)), {"input": "Hi.", "response_format": "pcm"})
    assert r.headers["Content-Type"] == "audio/pcm; rate=24000"
    assert len(r.read(4800)) == 4800
    heard.set()
    assert len(r.read()) == 9600


@pytest.mark.parametrize("fmt", ["pcm", "wav"])
def test_when_the_client_leaves_the_work_stops_and_the_next_one_is_served(serve, fmt):
    voice = Voice(endless)
    port = serve(voice)
    with socket.create_connection(("127.0.0.1", port)) as c:
        body = '{"input": "Hi.", "response_format": "%s"}' % fmt
        c.sendall(
            f"POST /v1/audio/speech HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n\r\n{body}".encode()
        )
        wait_for(lambda: voice.open)
        assert health(port)["speaking"] == 1
    wait_for(lambda: not voice.open)
    voice.speak = lambda text: [tone()]
    assert len(ask(port, {"input": "Hi.", "response_format": "pcm"}).read()) == 24000
    assert health(port)["speaking"] == 0


def test_a_client_that_stops_reading_does_not_keep_its_place(serve, monkeypatch):
    monkeypatch.setattr(server.Handler, "timeout", 0.3)
    voice = Voice(lambda text: itertools.repeat(tone(5)))
    r = ask(serve(voice), {"input": "Hi.", "response_format": "pcm"})
    r.read(10)
    wait_for(lambda: not voice.open)


def test_four_replies_at_once_and_the_fifth_waits(serve):
    go_on = threading.Event()
    voice = Voice(lambda text: [tone()] if go_on.wait(10) else [])
    port = serve(voice)
    threads = [
        threading.Thread(
            target=ask, args=(port, {"input": "Hi.", "response_format": "pcm"})
        )
        for _ in range(6)
    ]
    [t.start() for t in threads]
    wait_for(lambda: health(port)["speaking"] == 6 and voice.open == 4)
    go_on.set()
    [t.join() for t in threads]
    assert (voice.most, len(voice.texts)) == (4, 6)


def test_an_error_before_the_first_sound_is_an_answer_and_a_later_one_cuts_the_reply(
    serve,
):
    def nothing(text):
        raise ValueError("the text is empty")

    def broken(text):
        raise RuntimeError("no memory")

    def breaks_later(text):
        yield tone()
        raise RuntimeError("no memory")

    voice = Voice(nothing)
    port = serve(voice)
    pcm = {"input": "Hi.", "response_format": "pcm"}
    assert ask(port, pcm).status == 400
    voice.speak = broken
    r = ask(port, pcm)
    assert r.status == 500 and b"no memory" in r.read()
    voice.speak = lambda text: []
    assert [
        ask(port, {**pcm, "response_format": fmt}).status for fmt in ("pcm", "wav")
    ] == [500, 500]
    voice.speak = breaks_later
    with pytest.raises(http.client.IncompleteRead):
        ask(port, pcm).read()


def test_without_a_voice_the_answer_says_why(serve):
    r = ask(serve(None, "Files of the voice are not on this Mac."), {"input": "Hi."})
    assert r.status == 503 and b"not on this Mac" in r.read()


def raw(port, request):
    """Sends these bytes and returns everything that comes back until the server ends the connection."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(request)
        return b"".join(iter(lambda: s.recv(65536), b""))


def test_one_connection_can_ask_twice_and_an_old_client_gets_plain_bytes(serve):
    port = serve(Voice())
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    for _ in range(2):
        c.request(
            "POST",
            "/v1/audio/speech",
            '{"input": "Hi.", "response_format": "pcm"}',
            JSON,
        )
        assert len(c.getresponse().read()) == 24000
    reply = raw(
        port,
        b"POST /v1/audio/speech HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\n"
        b'Content-Length: 42\r\n\r\n{"input": "Hi.", "response_format": "pcm"}',
    )
    assert len(reply.split(b"\r\n\r\n", 1)[1]) == 24000


@pytest.mark.parametrize(
    "length, status", [("1000001", b"413"), ("-1", b"411"), ("many", b"411")]
)
def test_a_body_that_is_too_large_or_has_no_length_is_not_read(serve, length, status):
    reply = raw(
        serve(Voice()),
        f"POST /v1/audio/speech HTTP/1.1\r\nContent-Length: {length}\r\n\r\n".encode(),
    )
    assert reply.startswith(b"HTTP/1.1 " + status) and b'"error"' in reply


def test_wav_says_its_length(serve):
    r = ask(serve(Voice()), {"input": "hi", "response_format": "wav"})
    data = r.read()
    with wave.open(io.BytesIO(data)) as w:
        assert (
            w.getframerate(),
            w.getnchannels(),
            w.getsampwidth(),
            w.getnframes(),
        ) == (24000, 1, 2, 12000)
    assert struct.unpack("<I", data[4:8])[0] == len(data) - 8


def test_without_ffmpeg_mp3_becomes_wav_and_says_so(serve, monkeypatch):
    monkeypatch.setattr(audio, "has_ffmpeg", lambda: False)
    port = serve(Voice())
    r = ask(port, {"input": "hi", "speed": 2})  # mp3 is the default
    assert r.headers["Content-Type"] == "audio/wav" and r.read().startswith(b"RIFF")
    assert (
        r.headers["X-Scuba-Talk-Note"]
        == "speed has no effect without ffmpeg; mp3 needs ffmpeg, this is wav"
    )
    assert health(port)["formats"] == ["wav", "pcm"]


@needs_ffmpeg
@pytest.mark.parametrize(
    "fmt, content_type, first_bytes",
    [
        ("mp3", "audio/mpeg", (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")),
        ("opus", "audio/ogg", b"OggS"),
        ("aac", "audio/aac", (b"\xff\xf1", b"\xff\xf9")),
        ("flac", "audio/flac", b"fLaC"),
    ],
)
def test_compressed_formats_are_what_they_say(serve, fmt, content_type, first_bytes):
    r = ask(serve(Voice()), {"input": "hi", "response_format": fmt})
    assert r.headers["Content-Type"] == content_type and r.read().startswith(
        first_bytes
    )
    assert "X-Scuba-Talk-Note" not in r.headers


@needs_ffmpeg
@pytest.mark.parametrize("speed", [0.25, 0.5, 2, 4])
def test_speed_changes_the_length_and_not_the_tone(serve, speed):
    port = serve(Voice(lambda text: [tone(2.0, hz=130)]))
    sound = np.frombuffer(
        ask(port, {"input": "hi", "response_format": "pcm", "speed": speed}).read(),
        "<i2",
    )
    assert len(sound) == pytest.approx(48000 / speed, rel=0.1)
    waves = np.count_nonzero(np.diff(sound > 0)) / 2
    assert waves / (len(sound) / 24000) == pytest.approx(130, rel=0.05)


def test_a_program_on_all_addresses_keeps_its_port(monkeypatch):
    """bind works next to such a program, and the server would take 127.0.0.1 away from it. A stand-in for bind
    plays that here, because the firewall of macOS asks you about a real one."""
    with socket.create_server(("127.0.0.1", 0)) as other:
        monkeypatch.setattr(cfg, "PORT", other.getsockname()[1])
        monkeypatch.setattr(socket.socket, "bind", lambda *args: None)
        assert not doctor.port_is_free()
        monkeypatch.setattr(engine, "load", lambda name: Voice())
        monkeypatch.setattr(
            server, "Server", lambda *args: pytest.fail("the server took the port")
        )
        with pytest.raises(SystemExit, match=f"Port {cfg.PORT} can not be opened"):
            server.main()


def test_the_server_ends_only_when_nobody_speaks(serve, monkeypatch):
    monkeypatch.setattr(cfg, "IDLE_TIMEOUT", 0.4)
    go_on = threading.Event()
    port = serve(Voice(lambda text: [tone()] if go_on.wait(10) else []))
    t = threading.Thread(
        target=ask, args=(port, {"input": "Hi.", "response_format": "wav"})
    )
    t.start()
    time.sleep(1.5)  # a reply that takes longer than the idle time
    assert health(port)["speaking"] == 1
    go_on.set()
    t.join()
    assert serve.thread.is_alive()
    health(port)  # a look at it does not count as use
    wait_for(lambda: not serve.thread.is_alive(), 5)
