"""The installer, the agent and the doctor, with stand-ins for uv and launchctl: launchd is not asked."""
import os
import pathlib
import plistlib
import re
import signal
import socket
import subprocess
import sys

import pytest
from conftest import COMMAND, ROOT

from scuba_talk import config as cfg

BARE = "/usr/bin:/bin"


def environment(home, **settings):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SCUBA_TALK_", "XDG_", "HF_"))}
    return {**env, "HOME": str(home), "PATH": f"{home}/tools:{BARE}", "SCUBA_TALK_PORT": "0", **settings}


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as s:
        return str(s.getsockname()[1])


def script(path, text):
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"#!/bin/sh\n{text}\n")
    path.chmod(0o755)


WITHOUT_THE_MODEL = """
import runpy, sys
from scuba_talk import engine
engine.load = lambda name, online=True: None
sys.argv = sys.argv[1:]
runpy.run_module(sys.argv[0], run_name="__main__", alter_sys=True)
"""

# Holds the port of an agent from bootstrap to bootout, as launchd does.
LAUNCHCTL = """
import os, pathlib, plistlib, signal, socket, sys, time
verb, *rest = sys.argv[1:]
folder = pathlib.Path(__file__).parent
with (folder / "launchctl.log").open("a") as log:
    print(verb, *rest, file=log)
holder = folder / (pathlib.Path(rest[-1]).name.removesuffix(".plist") + ".holder")
if verb == "bootstrap":
    at = plistlib.loads(pathlib.Path(rest[-1]).read_bytes())["Sockets"]["Listeners"]
    port = socket.create_server((at["SockNodeName"], int(at["SockServiceName"])))
    if pid := os.fork():
        holder.write_text(str(pid))
    else:
        os.closerange(0, 3)
        time.sleep(60)
elif not holder.exists():
    sys.exit(113)
elif verb == "bootout":
    os.kill(int(holder.read_text()), signal.SIGTERM)
    holder.unlink()
"""


@pytest.fixture
def install(tmp_path):
    """install("local.mine", ...) runs the real script. What it installs is this program without the model."""
    (tmp_path / "run.py").write_text(WITHOUT_THE_MODEL)
    script(tmp_path / "bin/python", f'test "$1" = -m || exec "{sys.executable}" "$@"\n'
                                    f'shift; exec "{sys.executable}" "{tmp_path}/run.py" "$@"')
    script(tmp_path / "bin/scuba-talk", f'exec "{tmp_path}/bin/python" -m scuba_talk.cli "$@"')
    script(tmp_path / "tools/uv", f'mkdir -p "$UV_PROJECT_ENVIRONMENT"; cp -R "{tmp_path}/bin" "$UV_PROJECT_ENVIRONMENT"')
    (tmp_path / "launchctl.py").write_text(LAUNCHCTL)
    script(tmp_path / "tools/launchctl", f'exec "{sys.executable}" "{tmp_path}/launchctl.py" "$@"')

    def run(label, *args, **settings):
        env = environment(tmp_path, SCUBA_TALK_LABEL=label, **{"SCUBA_TALK_PORT": free_port(), **settings})
        return subprocess.run([ROOT / "scripts/install.sh", *args], env=env, capture_output=True, text=True)
    yield run
    for holder in tmp_path.glob("*.holder"):
        os.kill(int(holder.read_text()), signal.SIGTERM)


def test_the_agent_gets_the_settings_of_the_shell(install, tmp_path):
    odd, port = str(tmp_path / "a & b <c>"), free_port()
    r = install("local.mine", SCUBA_TALK_VOICE="Zoey", SCUBA_TALK_PORT=port, HF_HOME=odd, HF_TOKEN="a-token")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith(f"ok   agent   ~/Library/LaunchAgents/local.mine.plist, port {port}\n")
    agent = plistlib.loads((tmp_path / "Library/LaunchAgents/local.mine.plist").read_bytes())
    program, *arguments = agent["ProgramArguments"]
    assert pathlib.Path(program).is_file() and arguments == ["serve"]
    assert agent["Sockets"]["Listeners"] == {"SockNodeName": "127.0.0.1", "SockServiceName": port,
                                             "SockType": "stream", "SockFamily": "IPv4"}
    assert agent["EnvironmentVariables"] == {
        "PATH": f"{tmp_path}/tools:{BARE}", "HF_HOME": odd, "HF_HUB_OFFLINE": "1", "SCUBA_TALK_VOICE": "Zoey",
        "SCUBA_TALK_PORT": port, "SCUBA_TALK_IDLE_TIMEOUT": "300"}


def test_only_the_named_agent_is_removed(install, tmp_path):
    assert install("local.mine").returncode == 0
    plist = tmp_path / "Library/LaunchAgents/local.mine.plist"
    program = pathlib.Path(plistlib.loads(plist.read_bytes())["ProgramArguments"][0])
    said = install("local.other", "--uninstall").stdout
    assert plist.is_file() and program.is_file() and said.startswith("There was no agent local.other.")
    said = install("local.mine", "--uninstall").stdout
    assert not plist.exists() and not program.exists() and said.startswith("Removed local.mine.")
    uid = os.getuid()
    assert f"bootout gui/{uid}/local.mine" in (tmp_path / "launchctl.log").read_text().splitlines()


def test_when_the_new_port_is_taken_the_agent_from_before_goes_on(install, tmp_path):
    assert install("local.mine").returncode == 0
    plist = tmp_path / "Library/LaunchAgents/local.mine.plist"
    before = plist.read_bytes()
    with socket.create_server(("127.0.0.1", 0)) as s:
        r = install("local.mine", SCUBA_TALK_PORT=str(s.getsockname()[1]))
    assert r.returncode == 1 and r.stderr.startswith("The port is taken.") and plist.read_bytes() == before
    assert (tmp_path / "launchctl.log").read_text().splitlines()[-1] == f"bootstrap gui/{os.getuid()} {plist}"


@pytest.mark.parametrize("argument", ["--help", "--uninstal"])
def test_another_argument_shows_the_two_lines_and_changes_nothing(install, tmp_path, argument):
    before = sorted(tmp_path.rglob("*"))
    r = install("local.mine", argument)
    assert r.returncode == 2 and [line.split()[0] for line in r.stderr.splitlines()] == ["scripts/install.sh"] * 2
    assert sorted(tmp_path.rglob("*")) == before


def test_a_wrong_voice_changes_nothing(tmp_path):
    """`python -m scuba_talk.launchd` runs before the script touches launchd."""
    r = subprocess.run([sys.executable, "-m", "scuba_talk.launchd", "/venv", "/log"], capture_output=True, text=True,
                       env=environment(tmp_path, HF_HUB_OFFLINE="1"))
    assert r.returncode == 1 and r.stdout == "" and "not on this Mac" in r.stderr


def doctor(home, **settings):
    return subprocess.run([COMMAND, "doctor"], env=environment(home, **settings), capture_output=True, text=True)


def test_doctor_names_what_is_missing(tmp_path):
    r = doctor(tmp_path)
    assert r.returncode == 1
    assert re.findall(r"^(\w+) +(\w+)", r.stdout, re.M) == [("ok", "port"), ("FAIL", "voice"), ("warn", "ffmpeg")]


def test_doctor_checks_the_settings_of_the_installed_agent_and_does_not_start_it(tmp_path):
    script(tmp_path / "tools/launchctl", "exit 0")
    plist = tmp_path / "Library/LaunchAgents" / f"{cfg.LABEL}.plist"
    plist.parent.mkdir(parents=True)
    with socket.create_server(("127.0.0.1", 0)) as held:
        port = held.getsockname()[1]
        plist.write_bytes(plistlib.dumps({"EnvironmentVariables": {
            "SCUBA_TALK_VOICE": "Zoey", "SCUBA_TALK_PORT": str(port), "HF_HOME": str(tmp_path / "hf")}}))
        r = doctor(tmp_path)
        assert re.search(f"^ok +agent .*port {port}$", r.stdout, re.M) and re.search("^FAIL +voice", r.stdout, re.M)
        held.setblocking(False)
        with pytest.raises(BlockingIOError):
            held.accept()  # nobody connected: that would start the server
    assert re.search("^FAIL +agent", doctor(tmp_path).stdout, re.M)  # launchd has the agent, but not the port


def test_doctor_sees_that_launchd_does_not_have_the_agent(install, tmp_path):
    """`launchctl bootout`, or an installation that stopped on the way, leaves the file of the agent behind."""
    port = free_port()
    assert install("local.mine", SCUBA_TALK_PORT=port).returncode == 0
    subprocess.run([tmp_path / "tools/launchctl", "bootout", f"gui/{os.getuid()}/local.mine"], check=True)

    def says():
        return doctor(tmp_path, SCUBA_TALK_LABEL="local.mine").stdout.splitlines()[0]
    assert re.match("FAIL +agent .*scripts/install.sh again", says())
    with socket.create_server(("127.0.0.1", int(port))):  # another program has the port now
        assert re.match("FAIL +agent .*scripts/install.sh again", says())
