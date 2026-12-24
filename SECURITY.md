# Security

**What is loaded, and when.** The first command that speaks loads these six files, 65 MB in all. `scripts/install.sh` does that before it adds the agent.

| File | Bytes | SHA-256 |
| --- | --- | --- |
| `config.json` | 4,634 | `b5d0f88353638370d94035b7d73d7d6577c0554d78f8d7ecfd40490aae39ae85` |
| `tokenizer.json` | 277,967 | `691a00068fa7b989f2f3e5ae5daa2d1a5bb319f2d5360deafcfb19a8bb6e7936` |
| `model.q8.gguf` | 64,512,352 | `a7d9aad2cd6dc66473f24a08bc6d2939030ef4d751ef82349361fbef3272dbae` |
| `default-voice.safetensors` | 256,136 | `dc537478eaadc1a5257fcda2e3501ab81e14c111a5d95a5838f350db2afd0f1a` |
| `voices.jsonl` | 53,602 | `50a7de1a03d86e95fa6c490e8dda15dd74e764d3ec3f851253fa806cf2a9c5c6` |
| `voices/LMDIYE0Oa377Qh6Z.safetensors` | 256,136 | `45c582673cb20edb04ddcca2b5a8865ddfb0a82599efadb269021e87d20fbdd4` |

The first four are from [gradium/phonon-31m-en](https://huggingface.co/gradium/phonon-31m-en) at commit `92741c5b07d085ff840e26fea8ce43110b87852f`. The other two, the list of the voices and Easton, are from [gradium/phonon-voices](https://huggingface.co/gradium/phonon-voices) at commit `48cc4f312168a83651a71485b58640f09ad4bc36`. Both commits are in [engine.py](src/scuba_talk/engine.py), and `ptts` 0.10.1 names the same two. Another voice is one more file from the second place, 0.3 MB, when you use it for the first time.

They come from huggingface.co and its storage servers under hf.co, or from the server that you name in `HF_ENDPOINT`. No account is needed. A Hugging Face token on your Mac is not sent. [This test](tests/test_first_start.py) starts with an empty folder and compares what is there afterwards with the table.

uv loads the packages `ptts` and `numpy`, and Python when there is none. A uv that is not version 0.12 also loads `uv_build`, which builds Scuba Talk. `scripts/install.sh` accepts `ptts` and `numpy` only with the hashes in [uv.lock](uv.lock). `uv_build` has no hash there.

**What leaves the Mac after that.** Nothing from the installed command and the server. Every start reads the files from the disk. A command uses the network again only when a file is missing, and says so. The agent never does. [This test](tests/test_model.py) speaks in a sandbox without a network. The line with `uvx` in the README does use the network: at every start uv asks GitHub, and at times PyPI, for the newest version. Your text is not in these requests.

**What it keeps.** The files above, in the cache of Hugging Face: `~/.cache/huggingface/hub`. The log of the agent, `~/Library/Logs/scuba-talk/server.log`, has the start, the end and errors. The text of a request goes into no file. `scuba-talk say` writes the sound into a temporary file for afplay and deletes it, unless the command is killed while it plays.

**Who can use the server.** It listens on 127.0.0.1 and has no sign-in. Every program and every user of this Mac can ask it for speech. A web page can not: a request needs the JSON content type and the host name `127.0.0.1` or `localhost`.

**What it does not protect from.** The sound has no mark that says a machine made it. Say it yourself where people could take the voice for a person.

**Report a problem.** Use "Report a vulnerability" on the Security page of this repository.
