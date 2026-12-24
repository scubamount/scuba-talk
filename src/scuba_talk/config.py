"""The settings. Each one is an environment variable with a default."""
import os
import pathlib
import sys

VOICE = os.environ.get("SCUBA_TALK_VOICE") or "Easton"

try:
    PORT = int(os.environ.get("SCUBA_TALK_PORT") or 8880)
    # The server ends after this many seconds without a speech request.
    IDLE_TIMEOUT = float(os.environ.get("SCUBA_TALK_IDLE_TIMEOUT") or 300)
    if not (0 <= PORT < 65536 and IDLE_TIMEOUT >= 1):
        raise ValueError
except ValueError:
    sys.exit("SCUBA_TALK_PORT must be a number up to 65535, and SCUBA_TALK_IDLE_TIMEOUT 1 second or more.")

# The name of the agent in launchd.
LABEL = os.environ.get("SCUBA_TALK_LABEL") or "local.scuba-talk"
PLIST = pathlib.Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"

# Not a setting: the server has no sign-in, so it listens on this Mac only.
HOST = "127.0.0.1"
