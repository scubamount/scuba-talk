"""The voice. Phonon by Gradium makes the sound, through their package ptts.

The model and the voices are named with a commit, so every Mac gets the same files.
"""
import os
import signal
import sys

import ptts

MODEL = "hf://gradium/phonon-31m-en@92741c5b07d085ff840e26fea8ce43110b87852f"
VOICES = "hf://gradium/phonon-voices@48cc4f312168a83651a71485b58640f09ad4bc36"
SAMPLE_RATE = 24000

# The files are public. Without this, ptts sends the token of a Hugging Face login along.
os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
_OFFLINE = os.environ.get("HF_HUB_OFFLINE", "").lower() in ("1", "on", "yes", "true")

ptts.set_num_threads(2)  # the default, one for each core, is slower


class NoVoice(Exception):
    """Says in plain words why there is no voice."""


def _from_disk(read, online: bool = True):
    """Read files that are on this Mac. What is missing comes from Hugging Face, once."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        return read()
    except LookupError:
        if _OFFLINE or not online:
            raise NoVoice("Files of the voice are not on this Mac. `scuba-talk say hello` loads them once, "
                          "unless HF_HUB_OFFLINE is set.") from None
    except (OSError, RuntimeError) as e:  # nothing used the network, so a file on this Mac is damaged
        raise NoVoice(f"A file of the voice can not be read: {e}. Delete models--gradium--phonon-31m-en and "
                      "models--gradium--phonon-voices in ~/.cache/huggingface/hub. `scuba-talk say hello` loads "
                      "them again.") from None
    print("Loading what is missing from huggingface.co, once: 65 MB for the model, 0.3 MB for a voice.",
          file=sys.stderr, flush=True)
    os.environ["HF_HUB_OFFLINE"] = "0"
    ctrl_c = signal.signal(signal.SIGINT, signal.SIG_DFL)  # or Ctrl-C waits for the end of the download
    try:
        return read()
    except (LookupError, OSError) as e:
        reason = str(e).split(". If the repo is gated")[0]  # what follows is about an account, and none is needed
        raise NoVoice(f"The files did not come, and the first start needs a network. {reason}") from None
    finally:
        signal.signal(signal.SIGINT, ctrl_c)
        os.environ["HF_HUB_OFFLINE"] = "1"


def _english() -> dict:
    return {v["name"]: v["description"] for v in ptts.catalog_voices(VOICES) if v["language"] == "en"}


def voices() -> dict:
    """The name and the description of every English voice."""
    return _from_disk(_english)


def load(name: str, online: bool = True) -> ptts.TTS:
    """The model with this one voice. `load(name).stream(text)` speaks with it."""
    def read():
        names = list(_english())
        voice = next((n for n in names if n.casefold() == name.casefold()), None)
        if not voice:
            raise NoVoice(f"There is no English voice {name!r}. The voices: {', '.join(names)}")
        return ptts.TTS(MODEL, voice=voice, voice_catalog=VOICES, lang="en", quant="q8", device="cpu")
    return _from_disk(read, online)
