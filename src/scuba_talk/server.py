"""The server: POST /v1/audio/speech as OpenAI has it, and GET /health.

launchd holds the port while no process runs. The first connection starts this process, which takes over the
open socket. After IDLE_TIMEOUT seconds without a speech request it ends, and launchd waits for the next
connection. Started by hand, the server opens the port itself and ends by the same rule.
"""

import contextlib
import json
import select
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from itertools import chain

from . import audio, doctor, engine, launchd
from . import config as cfg

MAX_CHARS = 4096  # OpenAI's address has the same limit
MAX_BODY = 1_000_000  # bytes
AT_ONCE = (
    4  # replies at the same time, because each one needs about 80 MB while it is made
)
SPEED_MIN, SPEED_MAX = 0.25, 4


class ClientLeft(Exception):
    pass


def log(message: str) -> None:
    print(f"[scuba-talk] {message}", flush=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True  # a piece of sound leaves at once
    timeout = 30  # seconds for a client to send its request or to take the next piece of sound

    def version_string(self):
        return "scuba-talk"

    def log_message(self, *args):
        """No line for a request."""

    def send_error(self, code, message=None, explain=None):
        """Every error in OpenAI's form, also those of http.server. It ends the connection."""
        kind = "invalid_request_error" if code < 500 else "server_error"
        error = {
            "message": message or self.responses[code][0],
            "type": kind,
            "param": None,
            "code": None,
        }
        self.close_connection = True
        self._send(code, "application/json", json.dumps({"error": error}).encode())

    def _send(self, code: int, content_type: str, data: bytes, note: str = "") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if note:
            self.send_header("X-Scuba-Talk-Note", note)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        for i in range(
            0, len(data), 65536
        ):  # `timeout` holds for each write, and a player can read slowly
            self.wfile.write(data[i : i + 65536])

    def _is_local(self) -> bool:
        """A web page can point its own name at 127.0.0.1. Its requests carry that name, and stop here."""
        if self.headers.get("Host", "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost"):
            return True
        self.send_error(400, "the host name must be 127.0.0.1 or localhost")
        return False

    def do_GET(self):
        if not self._is_local():
            return
        if self.path != "/health":
            return self.send_error(404)
        self._send(
            200,
            "application/json",
            json.dumps(
                {
                    "ok": bool(self.server.voice),
                    "voice": cfg.VOICE,
                    "formats": list(audio.FORMATS)
                    if audio.has_ffmpeg()
                    else ["wav", "pcm"],
                    "max_chars": MAX_CHARS,
                    "speaking": len(self.server.speaking),
                    "idle_timeout": cfg.IDLE_TIMEOUT,
                }
            ).encode(),
        )

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal():
            return self.send_error(411)
        if int(length) > MAX_BODY:
            return self.send_error(413)
        body = self.rfile.read(int(length))
        if not self._is_local():
            return
        if self.path != "/v1/audio/speech":
            return self.send_error(404)
        try:
            body = (
                json.loads(body)
                if self.headers.get_content_type() == "application/json"
                else None
            )
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            return self.send_error(
                400,
                "the body must be a JSON object, sent with Content-Type: application/json",
            )

        # `voice`, `model` and `instructions` have no effect: the server has one voice.
        fields = {"response_format": "mp3", "speed": 1, "stream_format": "audio"}
        fields |= {name: value for name, value in body.items() if value is not None}
        text, fmt, speed = (
            fields.get("input"),
            fields["response_format"],
            fields["speed"],
        )
        if not isinstance(text, str) or not text.strip():
            return self.send_error(400, "input is missing")
        if len(text) > MAX_CHARS:
            return self.send_error(
                413, f"input has {len(text)} characters, the limit is {MAX_CHARS}"
            )
        if fmt not in list(audio.FORMATS):
            return self.send_error(
                400, f"response_format {fmt!r} is not one of {', '.join(audio.FORMATS)}"
            )
        if not isinstance(speed, (int, float)) or not SPEED_MIN <= speed <= SPEED_MAX:
            return self.send_error(
                400, f"speed must be a number from {SPEED_MIN} to {SPEED_MAX}"
            )
        if fields["stream_format"] != "audio":
            return self.send_error(400, "stream_format must be audio")
        if not self.server.voice:
            return self.send_error(503, self.server.problem)

        self.begun = False
        try:
            with self.server.reply():
                with self.server.slots, self.server.voice.stream(text) as sound:
                    pieces = map(
                        audio.pcm16,
                        audio.trim_start(self._until_the_client_leaves(sound)),
                    )
                    first = next(
                        pieces, b""
                    )  # an error up to here still gets its answer
                    if not first:
                        raise RuntimeError("the voice made no sound for this text")
                    pieces = chain([first], pieces)
                    if fmt == "pcm" and speed == 1:
                        return self._send_while_it_is_made(pieces)
                    whole = audio.encode(b"".join(pieces), fmt, speed)
                self._send(200, *whole)
        except (ClientLeft, ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as e:
            self.close_connection = True
            if self.begun:  # too late for an error: the end mark is missing, so the client can see that it is cut
                log(f"a reply was cut short: {e}")
            elif isinstance(e, ValueError):  # there is nothing to speak in this text
                self.send_error(400, str(e))
            else:
                log(f"{type(e).__name__}: {e}")
                self.send_error(500, str(e))

    def _until_the_client_leaves(self, sound):
        for samples in sound:
            if select.select([self.connection], [], [], 0)[
                0
            ] and not self.connection.recv(1, socket.MSG_PEEK):
                raise ClientLeft
            if len(samples):
                yield samples

    def _send_while_it_is_made(self, pieces) -> None:
        in_pieces = self.request_version == "HTTP/1.1"
        self.send_response(200)
        self.send_header("Content-Type", audio.FORMATS["pcm"][0])
        self.send_header(
            *(
                ("Transfer-Encoding", "chunked")
                if in_pieces
                else ("Connection", "close")
            )
        )
        self.end_headers()
        self.begun = True
        for piece in pieces:
            self.wfile.write(
                b"%x\r\n%b\r\n" % (len(piece), piece) if in_pieces else piece
            )
        if in_pieces:
            self.wfile.write(b"0\r\n\r\n")


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64
    timeout = 1  # seconds between two looks at the clock

    def __init__(self, voice, problem: str = "", sock=None):
        super().__init__((cfg.HOST, cfg.PORT), Handler, bind_and_activate=sock is None)
        if sock:
            self.socket.close()
            self.socket = sock
        self.voice, self.problem = voice, problem
        self.slots = threading.BoundedSemaphore(AT_ONCE)
        self.speaking = set()  # the threads with a reply that is not over
        self.used = time.monotonic()

    @contextlib.contextmanager
    def reply(self):
        """The server does not end while one of these is open."""
        self.speaking.add(threading.get_ident())
        try:
            yield
        finally:
            self.used = time.monotonic()
            self.speaking.discard(threading.get_ident())

    def process_request(self, request, client_address):
        """A connection in the last moment gets one more second to say what it wants."""
        self.used = max(self.used, time.monotonic() - cfg.IDLE_TIMEOUT + 1)
        super().process_request(request, client_address)

    def handle_error(self, request, client_address):
        if not isinstance(
            sys.exception(), OSError
        ):  # a client that breaks off is no error
            super().handle_error(request, client_address)

    def serve_until_idle(self) -> None:
        while self.speaking or time.monotonic() - self.used < cfg.IDLE_TIMEOUT:
            self.handle_request()


def main() -> None:
    sock = launchd.open_socket()
    try:
        voice, problem = engine.load(cfg.VOICE), ""
    except Exception as e:
        if not sock:
            raise
        # launchd would start a process again and again as long as this connection waits. So it gets an answer.
        voice, problem = None, str(e)
    try:
        if not sock and not doctor.port_is_free():
            raise OSError("a server or another program has it")
        server = Server(voice, problem, sock)
    except OSError as e:
        sys.exit(
            f"Port {cfg.PORT} can not be opened: {e}. SCUBA_TALK_PORT sets another one."
        )
    if problem:
        log(problem)
        server.used += (
            1 - cfg.IDLE_TIMEOUT
        )  # one second for the answer, then the process ends
    else:
        log(
            f"{cfg.VOICE} speaks at http://{cfg.HOST}:{server.server_address[1]}/v1, "
            f"and the server ends after {cfg.IDLE_TIMEOUT:g} s without a request"
        )
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_until_idle()
    log("ended")
