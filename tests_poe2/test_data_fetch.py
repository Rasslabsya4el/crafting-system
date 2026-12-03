"""Fetch of the PoE2 pin through a fake URL opener: hashes and sizes are checked, a wrong file is refused and nothing of it kept,
the cache is per source and never PoE1's folder, and PoE1's pin and cache stay as they were (#1836)."""

import hashlib
import io
from contextlib import contextmanager
from pathlib import Path

import pytest

import crafting_system
from crafting_system_poe2.data.errors import FetchError, HashMismatchError, MissingDataError
from crafting_system_poe2.data.fetch import cache_folder, fetch, read_verified_files, verify_cache
from crafting_system_poe2.data.pin import PIN, Pin, PinnedFile, RepoePin, WeightsPin

FIXTURES = Path(__file__).parent / "fixtures" / "data"
REPOE_NAMES = ("mods.json", "base_items.json", "stat_translations/stat_descriptions.json")
COMMIT = "1905f2adc28e07848cb925605c24e2c8bbf82197"


def pinned(name: str, data: bytes) -> PinnedFile:
    return PinnedFile(name, hashlib.sha256(data).hexdigest(), len(data))


def fixture_bytes() -> tuple[dict[str, bytes], bytes]:
    repoe = {name: (FIXTURES / "repoe" / name).read_bytes() for name in REPOE_NAMES}
    return repoe, (FIXTURES / "coe" / "data.json").read_bytes()


def fixture_pin() -> Pin:
    repoe, coe = fixture_bytes()
    return Pin(
        game="poe2",
        repoe=RepoePin("0.5.5.10", COMMIT, "https://example.invalid/repoe", tuple(pinned(n, b) for n, b in repoe.items())),
        weights=WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid/coe", (pinned("data.json", coe),)),
    )


class FakeWeb:
    """Serves bytes by URL and records every request."""

    def __init__(self, pages: dict[str, bytes]):
        self.pages = dict(pages)
        self.requested: list[str] = []

    @contextmanager
    def open(self, url: str):
        self.requested.append(url)
        if url not in self.pages:
            raise OSError(f"404 {url}")
        yield io.BytesIO(self.pages[url])


def fixture_web(pin: Pin) -> FakeWeb:
    repoe, coe = fixture_bytes()
    pages = {pin.repoe.url_for(name): data for name, data in repoe.items()}
    pages[pin.weights.url_for("data.json")] = coe
    return FakeWeb(pages)


def tree(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def test_urls_are_the_pinned_commit_and_data_patch():
    pin = fixture_pin()
    assert pin.repoe.url_for("mods.json") == f"https://example.invalid/repoe/{COMMIT}/data/mods.json"
    assert pin.weights.url_for("data.json") == "https://example.invalid/coe/0.5.5.5/data.json"


def test_fetch_downloads_verifies_and_caches_per_source(tmp_path):
    pin, repoe_bytes = fixture_pin(), fixture_bytes()[0]
    web = fixture_web(pin)
    results = fetch(pin, tmp_path, open_url=web.open)
    assert [(r.source, r.name, r.status) for r in results] == [
        ("repoe-fork-poe2", name, "downloaded") for name in REPOE_NAMES
    ] + [("craftofexile-poe2", "data.json", "downloaded")]
    assert tree(tmp_path / "repoe-fork-poe2" / "0.5.5.10") == repoe_bytes
    assert set(tree(tmp_path / "craftofexile-poe2" / "0.5.5.5")) == {"data.json"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["craftofexile-poe2", "repoe-fork-poe2"]
    verify_cache(pin, tmp_path)
    assert read_verified_files(pin.repoe, tmp_path) == repoe_bytes

    web.requested.clear()
    assert {r.status for r in fetch(pin, tmp_path, open_url=web.open)} == {"cached"}
    assert web.requested == []  # a cached, correct file makes no network call


@pytest.mark.parametrize(
    "spoil",
    [
        pytest.param(lambda data: data[:-1] + bytes([data[-1] ^ 1]), id="same size, other bytes"),
        pytest.param(lambda data: data + b" ", id="one byte too many"),
        pytest.param(lambda data: data[:-1], id="one byte short"),
    ],
)
def test_a_wrong_download_is_refused_and_nothing_is_kept(tmp_path, spoil):
    pin = fixture_pin()
    web = fixture_web(pin)
    url = pin.repoe.url_for("mods.json")
    web.pages[url] = spoil(web.pages[url])
    with pytest.raises(HashMismatchError, match="mods.json"):
        fetch(pin, tmp_path, open_url=web.open)
    folder = tmp_path / "repoe-fork-poe2" / "0.5.5.10"
    assert not (folder / "mods.json").exists()
    assert not list(folder.rglob("*.part"))


def test_a_spoilt_cached_file_is_repaired_by_fetch_and_refused_by_load(tmp_path):
    pin = fixture_pin()
    web = fixture_web(pin)
    fetch(pin, tmp_path, open_url=web.open)
    cached = cache_folder(pin.weights, tmp_path) / "data.json"
    cached.write_bytes(b"coedata={};")
    with pytest.raises(HashMismatchError, match="does not match the pin"):
        read_verified_files(pin.weights, tmp_path)
    with pytest.raises(HashMismatchError):
        verify_cache(pin, tmp_path)
    statuses = {r.name: r.status for r in fetch(pin, tmp_path, open_url=web.open)}
    assert statuses["data.json"] == "repaired"
    verify_cache(pin, tmp_path)


def test_missing_cache_and_network_failure_are_data_errors(tmp_path):
    pin = fixture_pin()
    with pytest.raises(MissingDataError, match="Run `"):
        read_verified_files(pin.repoe, tmp_path)
    with pytest.raises(FetchError, match="could not download"):
        fetch(pin, tmp_path, open_url=FakeWeb({}).open)


def test_a_poe2_fetch_leaves_the_poe1_cache_folder_and_pin_untouched(tmp_path):
    poe1_pin = Path(crafting_system.__file__).parent / "data" / "PIN.json"
    poe1_pin_before = poe1_pin.read_bytes()
    poe1_folder = tmp_path / "repoe-fork" / "3.29.3.3"  # PoE1's cache layout: <cache>/repoe-fork/<version>/
    poe1_folder.mkdir(parents=True)
    (poe1_folder / "mods.json").write_bytes(b'{"poe1": true}')
    before = tree(tmp_path / "repoe-fork")

    pin = fixture_pin()
    fetch(pin, tmp_path, open_url=fixture_web(pin).open)

    assert tree(tmp_path / "repoe-fork") == before
    assert poe1_pin.read_bytes() == poe1_pin_before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["craftofexile-poe2", "repoe-fork", "repoe-fork-poe2"]


def test_the_committed_pin_caches_apart_from_poe1(tmp_path):
    assert cache_folder(PIN.repoe, tmp_path) == tmp_path / "repoe-fork-poe2" / PIN.repoe.version
    assert cache_folder(PIN.weights, tmp_path) == tmp_path / "craftofexile-poe2" / PIN.weights.data_patch


def test_a_network_failure_mid_stream_leaves_no_part_file(tmp_path):
    pin = fixture_pin()

    class Breaks(io.BytesIO):
        def read(self, size=-1):
            if self.tell() > 0:
                raise OSError("connection reset")
            return super().read(10)

    @contextmanager
    def opener(url):
        yield Breaks(b"x" * 100)

    with pytest.raises(FetchError, match="connection reset"):
        fetch(pin, tmp_path, open_url=opener)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
