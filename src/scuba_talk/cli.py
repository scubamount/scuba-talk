"""The command: scuba-talk say, voices, serve and doctor."""

import argparse
import pathlib
import subprocess
import sys
import tempfile

from . import audio, engine
from . import config as cfg

SAMPLE = "Hello from your Mac. The tests are green, and the report is ready to read."


def say(text: str, voice: str, out: str | None = None) -> None:
    """Speak on this Mac, or write a file. The end of its name says the format."""
    fmt = pathlib.Path(out).suffix[1:].lower() if out is not None else "wav"
    if fmt not in audio.FORMATS:
        sys.exit(f"The name of the file must end with .{', .'.join(audio.FORMATS)}")
    if fmt not in ("wav", "pcm") and not audio.has_ffmpeg():
        sys.exit(f".{fmt} needs ffmpeg: https://ffmpeg.org")
    with engine.load(voice).stream(text) as sound:
        pcm = b"".join(map(audio.pcm16, audio.trim_start(sound)))
        data = audio.encode(pcm, fmt)[1]
    if out is not None:
        pathlib.Path(out).write_bytes(data)
        return
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder, "scuba-talk.wav")
        path.write_bytes(data)
        subprocess.run(["afplay", path], check=True)


def main() -> None:
    ap = argparse.ArgumentParser(
        prog="scuba-talk",
        description="Text to speech on this Mac, with one fixed voice.",
    )
    if sys.argv[1:] == ["--version"]:
        from importlib.metadata import version

        print("scuba-talk", version("scuba-talk"))
        return
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("say", help="speak a text, or write it to a file")
    p.add_argument(
        "text", nargs="+", help="the text, or - to read it from the standard input"
    )
    p.add_argument(
        "--out",
        metavar="FILE",
        help="write FILE instead: " + ", ".join(audio.FORMATS),
    )
    p = sub.add_parser("voices", help="list the English voices, or hear one")
    p.add_argument("name", nargs="*")
    sub.add_parser(
        "serve", help="answer POST /v1/audio/speech until nobody asks any more"
    )
    sub.add_parser("doctor", help="show what is there and what is missing")
    a = ap.parse_args()
    try:
        if a.command == "say":
            say(
                sys.stdin.read() if a.text == ["-"] else " ".join(a.text),
                cfg.VOICE,
                a.out,
            )
        elif a.command == "serve":
            from . import server

            server.main()
        elif a.command == "doctor":
            from . import doctor

            sys.exit(doctor.main())
        elif a.name:
            say(SAMPLE, " ".join(a.name))
        else:
            for name, description in engine.voices().items():
                print(f"{name:27}{description}")
    except (
        engine.NoVoice,
        audio.EncodeError,
        ValueError,
        OSError,
        subprocess.CalledProcessError,
    ) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
