"""`scuba-talk doctor`: is everything there? It only reads, and does not use the network.

When the agent is installed, this checks the settings of the agent instead of the shell's.
"""
import importlib
import os
import pathlib
import plistlib
import socket
import subprocess

from . import audio, engine
from . import config as cfg


def port_is_free() -> bool:
    """bind fails when a server has the port on 127.0.0.1, or launchd for the agent. Next to a program on all
    addresses bind works, but that program answers. A connection starts the agent, so bind comes first."""
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((cfg.HOST, cfg.PORT))
        except OSError:
            return False
    with socket.socket() as s:
        return s.connect_ex((cfg.HOST, cfg.PORT)) != 0


def checks():
    """Yields (result, name, detail). FAIL: without this the server can not speak."""
    if cfg.PLIST.is_file():
        os.environ.update(plistlib.loads(cfg.PLIST.read_bytes())["EnvironmentVariables"])
        importlib.reload(cfg)
        plist = f"~/{cfg.PLIST.relative_to(pathlib.Path.home())}"
        asked = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{cfg.LABEL}"], capture_output=True)
        if asked.returncode == 0 and not port_is_free():
            yield "ok", "agent", f"{plist}, port {cfg.PORT}"
        else:
            yield "FAIL", "agent", f"launchd does not hold port {cfg.PORT} for {plist}. Run scripts/install.sh again"
    elif port_is_free():
        yield "ok", "port", f"{cfg.PORT} is free"
    else:
        yield "FAIL", "port", f"{cfg.PORT} is taken by a server or another program. SCUBA_TALK_PORT sets another one"

    try:
        engine.load(cfg.VOICE, online=False)
        yield "ok", "voice", cfg.VOICE
    except engine.NoVoice as e:
        yield "FAIL", "voice", str(e)

    if not audio.has_ffmpeg():
        yield "warn", "ffmpeg", "not found: every format but pcm is sent as wav, and speed has no effect"
        return
    listed = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    missing = [e for e in ("libmp3lame", "libopus", "aac", "flac") if f" {e} " not in listed]
    yield "warn" if missing else "ok", "ffmpeg", f"without {', '.join(missing)}" if missing else "found"


def main() -> int:
    failed = 0
    for result, name, detail in checks():
        print(f"{result:5}{name:8}{detail}")
        failed |= result == "FAIL"
    return failed
