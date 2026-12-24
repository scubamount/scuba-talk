"""README, NOTICE and SECURITY.md say what the program does."""
import importlib.metadata
import re

import ptts
from conftest import ROOT

from scuba_talk import engine


def read(name):
    return (ROOT / name).read_text()


def test_the_model_and_the_voices_are_the_ones_that_this_ptts_names_and_the_texts_say_so():
    assert (engine.MODEL, engine.VOICES) == (ptts.DEFAULT_MODEL, ptts.DEFAULT_VOICE_CATALOG)
    for address in (engine.MODEL, engine.VOICES):
        assert address.split("@")[1] in read("SECURITY.md") and address.split("@")[1] in read("NOTICE")


def test_notice_has_every_package_with_the_licence_from_its_metadata():
    for package in importlib.metadata.distributions():
        name = package.metadata["Name"].replace("_", "-")
        licence = package.metadata.get("License-Expression") or package.metadata.get("License")
        if name != "scuba-talk":
            assert re.search(rf"^  (.*, )?{name}(, \S+)?  +{re.escape(licence)}  +https://", read("NOTICE"), re.M), (name, licence)


def test_the_settings_in_the_readme_are_all_there_are():
    table = re.findall(r"^\| `(SCUBA_TALK_\w+)`", read("README.md"), re.M)
    assert table == re.findall(r'environ\.get\("(SCUBA_TALK_\w+)"', read("src/scuba_talk/config.py"))


def test_the_shell_blocks_have_no_comments():
    """zsh, the shell of macOS, takes a # in a pasted line as one more argument."""
    blocks = re.findall(r"^```sh\n(.*?)^```", read("README.md"), re.M | re.S)
    assert blocks and "#" not in "".join(blocks)


def test_every_link_to_a_file_leads_somewhere():
    for text in ("README.md", "SECURITY.md"):
        for link in re.findall(r"\]\((?!https:|#)([^)]+)\)", read(text)):
            assert (ROOT / link).is_file(), link
