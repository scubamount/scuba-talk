"""The agent for launchd, the part of macOS that starts programs.

launchd holds the port. When somebody connects, it starts the server and hands over the open socket.
`python -m scuba_talk.launchd <venv> <log file>` prints the agent for scripts/install.sh.
"""
import ctypes
import os
import plistlib
import socket
import sys

from . import config as cfg

# launchd starts a program with an almost empty environment. These come from the shell that installs it:
# PATH leads to ffmpeg, the others to the folder with the model.
FROM_THE_SHELL = ("PATH", "HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "XDG_CACHE_HOME")


def agent(venv: str, log: str) -> dict:
    return {
        "Label": cfg.LABEL,
        "ProgramArguments": [f"{venv}/bin/scuba-talk", "serve"],
        "EnvironmentVariables": {
            **{name: os.environ[name] for name in FROM_THE_SHELL if name in os.environ},
            "HF_HUB_OFFLINE": "1",  # the agent never loads anything
            "SCUBA_TALK_VOICE": cfg.VOICE,
            "SCUBA_TALK_PORT": str(cfg.PORT),
            "SCUBA_TALK_IDLE_TIMEOUT": f"{cfg.IDLE_TIMEOUT:g}",
        },
        "Sockets": {"Listeners": {"SockNodeName": cfg.HOST, "SockServiceName": str(cfg.PORT),
                                  "SockType": "stream", "SockFamily": "IPv4"}},
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "ProcessType": "Interactive",
    }


def open_socket():
    """The socket that launchd opened for this process, or None when launchd did not start it."""
    libc = ctypes.CDLL(None)
    fds, count = ctypes.POINTER(ctypes.c_int)(), ctypes.c_size_t()
    if not hasattr(libc, "launch_activate_socket") or \
            libc.launch_activate_socket(b"Listeners", ctypes.byref(fds), ctypes.byref(count)):
        return None
    sock = socket.socket(fileno=fds[0]) if count.value else None
    libc.free(fds)
    return sock


if __name__ == "__main__":
    from . import engine
    try:
        engine.load(cfg.VOICE)  # the first time this loads the model
    except engine.NoVoice as e:
        sys.exit(str(e))
    sys.stdout.buffer.write(plistlib.dumps(agent(*sys.argv[1:3])))
