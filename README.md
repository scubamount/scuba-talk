<a href="https://scubalabs.pages.dev/"><img src="docs/header.png" width="1280" alt="Scuba Talk: A voice for your agent. A glass speaker sends out two waves."></a>
# Scuba Talk

Give your agent one English voice on your Mac. Scuba Talk reads text aloud from the command line or through an OpenAI-compatible speech endpoint. Your text stays on the Mac.

[Listen to the default voice, Easton](#hear-it), then [preview Zoey and save a WAV](#choose-the-voice). When you [run the server](#run-the-server), apps can send text but can’t switch voices.

## Hear it

You need macOS 15 or later, on Apple silicon or Intel, [uv](https://docs.astral.sh/uv/) and git. `xcode-select --install` gets git from Apple.

```sh
uvx --from git+https://github.com/scubamount/scuba-talk scuba-talk say "Hello from your Mac."
```

To save the result without playing it, add `--out hello.wav`. The first run downloads the program, `ptts` and NumPy (about 13 MiB together on Apple silicon), and [65 MB for the model and voice](SECURITY.md). If you need Python, `uv` downloads it too. `uvx` checks GitHub at each start. The installed command below works offline once it has your voice.

- **One voice.** You choose it once. Every program gets it in every reply, and a request can not change it. The same text sounds the same each time.
- **Streaming.** The server can send `pcm` as it makes it. It skips quiet audio before the first word. See the [numbers](#numbers).
- **Gone when nobody asks.** macOS starts the server with the first request. It ends after five minutes without one.

## Choose the voice

```sh
uv tool install git+https://github.com/scubamount/scuba-talk
scuba-talk voices
scuba-talk voices Zoey
SCUBA_TALK_VOICE=Zoey scuba-talk say "Hello." --out hello.wav
```

The first line installs the command. If the shell does not find it, run `uv tool update-shell` and open a new terminal. `voices` lists the 42 English voices with a description, and with a name it plays one. `SCUBA_TALK_VOICE` sets the voice. The default is Easton. `--out` writes a file and plays nothing.

## Run the server

```sh
scuba-talk serve
```

If port 8880 is taken, run `SCUBA_TALK_PORT=0 scuba-talk serve` and use the port it prints instead of 8880 below.

In a second terminal:

```sh
curl http://127.0.0.1:8880/v1/audio/speech -H 'Content-Type: application/json' \
  -d '{"input": "Hello from your Mac.", "response_format": "wav"}' -o hello.wav
afplay hello.wav
```

To let macOS start it, stop this server with Ctrl-C and install the agent:

```sh
git clone https://github.com/scubamount/scuba-talk
cd scuba-talk
scripts/install.sh
```

launchd, the part of macOS that starts programs, then holds port 8880 and starts the server when a request comes. The agent has its own copy of the program and the settings of your shell, so install again after a change. `scripts/install.sh --uninstall` removes it. `scuba-talk doctor` shows what is there:

```text
ok   agent   ~/Library/LaunchAgents/local.scuba-talk.plist, port 8880
ok   voice   Easton
ok   ffmpeg  found
```

## Use it from a program

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8880/v1", api_key="not-used")
speech = client.audio.speech.create(model="any", voice="any", input="Hello from your Mac.", response_format="wav")
speech.write_to_file("hello.wav")
```

Set `api_key` to a placeholder, as here. Without it the client sends your real key from `OPENAI_API_KEY` to this server.

| Field | What it does |
| --- | --- |
| `input` | The text, up to 4,096 characters. |
| `response_format` | `mp3` (the default), `wav`, `pcm`, `opus`, `aac` or `flac`. `pcm` is 16 bit mono at 24 kHz and goes out while it is made. |
| `speed` | From 0.25 to 4. |
| `voice`, `model`, `instructions` | Nothing. The server has one voice. |

`speed` and every format but `wav` and `pcm` need [ffmpeg](https://ffmpeg.org). Without it `speed` has no effect, and those formats come as WAV, labelled as WAV. The header `X-Scuba-Talk-Note` says so. When a client goes away, the work for it stops.

## Let your agent speak

Claude Code can say one sentence when its work is done, and another one when it waits for you. Put this into `~/.claude/settings.json`:

```json
{
  "hooks": {
    "Stop": [{"hooks": [{"type": "command", "async": true, "command": "scuba-talk say 'The work is done.'"}]}],
    "Notification": [{"hooks": [{"type": "command", "async": true, "command": "jq -r .message | scuba-talk say -"}]}]
  }
}
```

The first one speaks after every answer. The second one speaks each notification of Claude Code, for example "Claude needs your permission". With `async` the agent does not wait for the voice. Both need the command from `uv tool install`, and `jq` is part of macOS. The [documentation of the hooks](https://code.claude.com/docs/en/hooks) has more events. [llms.txt](llms.txt) tells other agents how to use Scuba Talk.

## How it works

[Phonon](https://github.com/gradium-ai/xn-ptts) by Gradium makes the sound. It is an English model with 31 million parameters and runs on the processor. Scuba Talk loads one version of it with one voice. [SECURITY.md](SECURITY.md) lists every file.

## Numbers

For “Hello from your Mac.” in the default voice, the old stream started with 143 ms of near silence. That fell to 23 ms. In two runs, speech would start after 47 and 58 ms, down from 163 and 162 ms. Each run alternated 20 requests to each running server on a busy M4 Pro on 2026-12-28. The times are medians.

`uv run python scripts/onset.py` measures this without playing anything. It counts the first sample at or above 1% of full scale as speech. It includes time to receive the data and play the quiet part, but no speaker or player buffering.

The table below is from an earlier version, **before** the shorter lead. It measures the first byte, not the first word. One run on 2026-12-23, on an Apple M4 Pro with 12 cores and macOS 27.2.1. Other programs used about a third of the processor. The server needed up to 406 MB of memory for one reply at a time. In five more runs, four long replies at once needed 600 to 715 MB.

| | First byte | Whole reply |
| --- | --- | --- |
| No process yet, one sentence as `pcm` | 0.20 s | 0.28 s for 5.6 s of speech |
| The server runs, one sentence as `pcm` | 0.005 s | 0.09 s for 5.6 s of speech |
| The server runs, 4,004 characters as `pcm` | 0.007 s | 2.7 s for 199 s of speech |
| `scuba-talk say`, one sentence | | 0.33 s before playback |

`uv run python scripts/measure.py` in the repository measures your Mac. The method is at the top of [the script](scripts/measure.py).

## Settings

These are environment variables. The agent keeps the values from its installation.

| Variable | Default | Meaning |
| --- | --- | --- |
| `SCUBA_TALK_VOICE` | `Easton` | The voice. A name that is not in the list stops the start. |
| `SCUBA_TALK_PORT` | `8880` | The port on 127.0.0.1. |
| `SCUBA_TALK_IDLE_TIMEOUT` | `300` | Seconds without a speech request until the server ends, at least 1. |
| `SCUBA_TALK_LABEL` | `local.scuba-talk` | The name of the agent in launchd. |

## Limits

- English only. The maker's models for other languages are not free for commercial use, so they are not used here.
- It reads code and addresses badly. A web address with 60 characters takes 8.7 s, a sentence with 62 characters 3.7 s.
- Four of the 42 voices read a text of 298 words, and a speech recognition program got every word back, except one stumble in `--save-dev`. The tests check only that there is sound and that its length fits.
- The voices are synthetic. Say so where people could take them for a person.
- Only `pcm` goes out while it is made. The other formats and `scuba-talk say` wait for the whole sound.
- The server makes four replies at the same time, and more have to wait. A client that takes no sound for 30 seconds loses the rest.
- Two programs that speak at once are heard at once.
- There is no sign-in. Every program on the Mac can use the server.

## What changed in 0.1.1

There’s less silence before the first word. If a script passes an empty filename to `--out`, the command reports an error instead of reading your text aloud. Run `scuba-talk --version` to check your installation.

## Tests and licence

`uv run pytest` speaks with the real model and plays nothing. `uv run pytest -m "not model"` needs no model and no network.

[Apache-2.0](LICENSE). The model and the voices are under Apache-2.0 too. [NOTICE](NOTICE) lists every package. Scuba Talk is not affiliated with Gradium, OpenAI, Anthropic or Apple.

Part of [Scuba Labs](https://scubalabs.pages.dev/).

The code is open under the Apache License 2.0. The Scuba Labs name, signs, pictures, films and design are not part of that license.
