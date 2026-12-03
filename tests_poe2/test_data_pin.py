"""The PoE2 pin file: what the committed `PIN.json` holds, and what a pin refuses (#1836)."""

import json

import pytest

from crafting_system_poe2.data.errors import PinFileError
from crafting_system_poe2.data.normalize import REPOE_FILES
from crafting_system_poe2.data.pin import PIN, PIN_FILE, PinnedFile, load_pin, pin_from_document
from crafting_system_poe2.data.weights import COE_FILE

SHA = "0" * 64


def test_the_committed_pin_names_poe2_and_its_two_sources():
    assert PIN.game == "poe2"
    assert PIN.repoe.base_url == "https://raw.githubusercontent.com/repoe-fork/poe2"
    assert tuple(f.name for f in PIN.repoe.files) == REPOE_FILES
    assert PIN.weights.source == "Craft of Exile"
    assert PIN.weights.url_for(COE_FILE) == f"https://beta.craftofexile.com/json/poe2/{PIN.weights.data_patch}/data.json"
    assert load_pin(PIN_FILE) == PIN


def document() -> dict:
    return json.loads(PIN_FILE.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "spoil, message",
    [
        (lambda d: d.update(game="poe1"), "game must be 'poe2'"),
        (lambda d: d["repoe"].update(commit="abc"), "commit"),
        (lambda d: d["repoe"].update(version="../x"), "folder name"),
        (lambda d: d["weights"].update(date="26.11.2026"), "date"),
        (lambda d: d["weights"].update(data_patch="a/b"), "folder name"),
        (lambda d: d["repoe"]["files"][0].update(name="../mods.json"), "plain names"),
        (lambda d: d["repoe"]["files"][0].update(sha256="ABC"), "sha256"),
        (lambda d: d["repoe"]["files"][0].update(size=0), "size"),
        (lambda d: d["repoe"]["files"].append(dict(d["repoe"]["files"][0])), "twice"),
        (lambda d: d["weights"].pop("source"), "source, data_patch, date"),
        (lambda d: d["weights"].update(base_url="http://x"), "https"),
    ],
)
def test_a_pin_that_does_not_fit_is_refused(tmp_path, spoil, message):
    raw = document()
    spoil(raw)
    with pytest.raises(ValueError, match=message):
        pin_from_document(raw)
    path = tmp_path / "PIN.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(PinFileError, match="cannot be used"):
        load_pin(path)


@pytest.mark.parametrize("name", ["", "a//b", "a/../b", "/abs", "a\\b", "CON", "x:y", "dir/"])
def test_a_pinned_file_name_cannot_climb_out(name):
    with pytest.raises(ValueError):
        PinnedFile(name, SHA, 1)


def test_a_sub_folder_name_is_accepted():
    assert PinnedFile("stat_translations/stat_descriptions.json", SHA, 1).name.count("/") == 1
