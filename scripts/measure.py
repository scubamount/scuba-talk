"""Measure how fast Scuba Talk speaks on this Mac, with the real server process.

    uv run python scripts/measure.py [--rounds 7]

cold    A new server process gets one sentence. The clock starts with the process and stops at the first
        byte of pcm, and again at the last one. The model is on the disk already.
warm    The same for the next requests to a server that runs: the sentence, and a text of about 4000 characters.
say     `scuba-talk say` from its start to its end, with a program that does nothing in the place of afplay.
        So this is the time before you would hear something.
memory  The most that a server process had in use (ru_maxrss): after the sentence, after everything above with
        one reply at a time, and after the long text four times at once.

Each time is the median of the rounds. At the end it shows how long some texts are when they are spoken.
"""

import argparse
import concurrent.futures
import contextlib
import datetime
import http.client
import json
import os
import pathlib
import platform
import statistics
import subprocess
import sys
import tempfile
import time

COMMAND = str(pathlib.Path(sys.executable).with_name("scuba-talk"))
SENTENCE = "Your tests are green. I pushed the branch, and the deploy starts at half past four this afternoon."
LINES = [
    "The water is clear this morning and the wind is low.",
    "Please put the blue box on the table next to the door.",
    "Seven boats left the harbour a little before noon.",
    "The next train to the coast leaves from platform four.",
    "We can read the rest of this page together tomorrow.",
]
LONG = " ".join(LINES * 15)
TEXTS = {
    "a sentence": "The report is ready, and the tests are green on every machine.",
    "a web address": "https://github.com/scubamount/scuba-talk/blob/main/README.md",
    "a line of code": "def pcm16(x): return (np.clip(x, -1, 1) * 32767).astype('<i2')",
}


@contextlib.contextmanager
def server(memory: list):
    """Yields the port of a new server process. When it is over, its most memory in MB is in the list."""
    p = subprocess.Popen(
        [COMMAND, "serve"],
        env={**os.environ, "SCUBA_TALK_PORT": "0"},
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        yield int(p.stdout.readline().split("127.0.0.1:")[1].split("/")[0])
    finally:
        p.terminate()
        _, p.returncode, used = os.wait4(p.pid, 0)
        memory.append(used.ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3))


def ask(port: int, text: str) -> tuple:
    """The clock at the first byte and at the last one, and the length of the speech in seconds."""
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request(
        "POST",
        "/v1/audio/speech",
        json.dumps({"input": text, "response_format": "pcm"}),
        {"Content-Type": "application/json"},
    )
    r = c.getresponse()
    assert r.status == 200, r.read()
    first, first_at = r.read(1), time.perf_counter()
    rest = r.read()
    return first_at, time.perf_counter(), len(first + rest) / 48000


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Measure how fast Scuba Talk speaks on this Mac."
    )
    ap.add_argument("--rounds", type=int, default=7)
    rounds = range(ap.parse_args().rounds)
    chip = subprocess.run(
        ["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True
    ).stdout.strip()
    print(
        f"{chip or platform.machine()}, {os.cpu_count()} cores, macOS {platform.mac_ver()[0]}, {datetime.date.today()}, "
        f"load average {os.getloadavg()[0]:.1f}\n\n{'':24}first byte    whole reply   speech"
    )

    def show(name, times):
        first, whole, speech = (statistics.median(t) for t in zip(*times))
        print(f"{name:24}{first:9.3f} s{whole:12.2f} s{speech:7.1f} s")

    times, small, large, four = [], [], [], []
    for _ in rounds:
        start = time.perf_counter()
        with server(small) as port:
            first, whole, speech = ask(port, SENTENCE)
        times.append((first - start, whole - start, speech))
    show("cold, one sentence", times)
    with server(large) as port:
        ask(port, SENTENCE)
        for name, text in (
            ("warm, one sentence", SENTENCE),
            (f"warm, {len(LONG)} characters", LONG),
        ):
            times = []
            for _ in rounds:
                start = time.perf_counter()
                first, whole, speech = ask(port, text)
                times.append((first - start, whole - start, speech))
            show(name, times)
        lengths = {
            name: statistics.median(ask(port, text)[2] for _ in rounds)
            for name, text in TEXTS.items()
        }
    with server(four) as port, concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda text: ask(port, text), [LONG] * 4))
    with tempfile.TemporaryDirectory() as folder:
        pathlib.Path(folder, "afplay").write_text("#!/bin/sh\n")
        pathlib.Path(folder, "afplay").chmod(0o755)
        times = []
        for _ in rounds:
            start = time.perf_counter()
            subprocess.run(
                [COMMAND, "say", SENTENCE],
                check=True,
                env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"},
            )
            times.append(time.perf_counter() - start)
    print(f"{'say, one sentence':24}{statistics.median(times):9.3f} s\n")
    print(
        f"memory: {statistics.median(small):.0f} MB for the sentence, {large[0]:.0f} MB after everything, "
        f"{four[0]:.0f} MB after four long texts at once\n"
    )
    for name, seconds in lengths.items():
        print(f"{name:16}{len(TEXTS[name])} characters{seconds:6.1f} s of speech")


if __name__ == "__main__":
    main()
