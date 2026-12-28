"""Time the start of speech in a PCM reply without playing it.

    uv run python scripts/onset.py ["A sentence."]

The first peak at -40 dBFS is a proxy for speech, not a hearing test. A player
that starts immediately still has to play the quiet samples before that peak.
The estimate accounts for late chunks, but not a device or player buffer.
"""

import contextlib
import http.client
import json
import os
import statistics
import sys
import time

import numpy as np

from measure import server


def request(port, text):
    body = json.dumps({"input": text, "response_format": "pcm"})
    with contextlib.closing(
        http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    ) as client:
        start = time.perf_counter()
        client.request(
            "POST", "/v1/audio/speech", body, {"Content-Type": "application/json"}
        )
        response = client.getresponse()
        if response.status != 200:
            raise RuntimeError(response.read())
        pcm = bytearray()
        arrivals = []
        while chunk := response.read1(65536):
            arrivals.append((time.perf_counter() - start, len(pcm)))
            pcm.extend(chunk)
    active = np.abs(np.frombuffer(pcm, "<i2").astype(np.int32)) >= 328
    if not active.any():
        raise ValueError("No peak at -40 dBFS")
    peak = int(active.argmax()) * 2
    elapsed = 0
    for arrived, offset in arrivals:
        if offset > peak + 1:
            break
        elapsed = max(elapsed, arrived + max(0, peak - offset) / 48000)
        at_peak = arrived
    return arrivals[0][0], at_peak, peak / 48000, elapsed


if __name__ == "__main__":
    text = sys.argv[1] if len(sys.argv) > 1 else "Hello from your Mac."
    print(f"{text!r}, load {os.getloadavg()[0]:.1f}, 20 warm requests")
    with server([]) as port:
        request(port, text)
        times = [request(port, text) for _ in range(20)]
    for label, samples in zip(
        ("First byte", "First peak received", "Quiet lead", "Estimated onset"),
        zip(*times),
    ):
        print(f"{label}: {statistics.median(samples) * 1000:.1f} ms")
