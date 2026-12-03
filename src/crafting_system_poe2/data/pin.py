"""The pinned PoE2 data: two sources, each with its version and the sha256 and size every file must have.

Copied from PoE1's `crafting_system.data.pin` and reworked (ADR-0066: copy, do not import). The pin is the file `PIN.json`
next to this module; `PIN` below is that file, loaded once. It names its game (`poe2`) and two sources:

- `repoe`: the repoe-fork PoE2 export (`https://repoe-fork.github.io/poe2/` is served from the git repository
  `repoe-fork/poe2`). The site serves "latest" and overwrites it each patch, so the pin names a git commit of that repository;
  a raw.githubusercontent.com URL on that commit never changes. Cached under `<cache>/repoe-fork-poe2/<version>/`.
- `weights`: Craft of Exile's PoE2 data file, whose per-class mod weights are the weights of the planner (owner, 2026-12-03:
  PoE2's client ships only 0/1 spawn weights, and Craft of Exile's estimates are taken as the truth). It is served per data
  patch (`<base_url>/<data_patch>/data.json`); the pin keeps the source's name, the data patch and the date the file was
  published, so the weights carry where they came from. Cached under `<cache>/craftofexile-poe2/<data_patch>/`.

Moving to a new patch (1.0 on 2026-12-11) is a new `PIN.json` (new commit, version, data patch, hashes), not new code.

A pinned file name is a path inside the source's folder: one or more plain names joined by `/` (the export keeps its stat
translations in a sub-folder, `stat_translations/stat_descriptions.json`); no part can climb out of the cache folder.
"""

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from .errors import PinFileError

PIN_FILE = Path(__file__).with_name("PIN.json")
GAME = "poe2"
REPOE_CACHE_NAME = "repoe-fork-poe2"  # never PoE1's `repoe-fork`: the two games' caches do not mix
WEIGHTS_CACHE_NAME = "craftofexile-poe2"

_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_WINDOWS_DEVICE = re.compile(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?", re.IGNORECASE)


def is_plain_name(name: str) -> bool:
    """A single file or folder name: it cannot climb out of, or nest inside, a cache folder.

    Also refused, because Windows treats them specially: a `:` (an alternate data stream, or a drive), a trailing dot or space
    (silently dropped), and the device names CON, PRN, AUX, NUL, COM1-9 and LPT1-9 with or without an extension.
    """
    return (
        bool(name)
        and name not in (".", "..")
        and not any(c in name for c in ("/", "\\", "\0", ":"))
        and not name.endswith((".", " "))
        and not _WINDOWS_DEVICE.fullmatch(name)
    )


def name_parts(name: str) -> tuple[str, ...]:
    """The parts of a pinned file name (`a/b.json` gives `("a", "b.json")`); a part that is not a plain name is a `ValueError`."""
    parts = tuple(name.split("/"))
    if not all(is_plain_name(part) for part in parts):
        raise ValueError(f"pinned file name must be plain names joined by '/', got {name!r}")
    return parts


@dataclass(frozen=True)
class PinnedFile:
    """One file of a source: its path in the source's folder, sha256 (lowercase hex) and size in bytes."""

    name: str
    sha256: str
    size: int

    def __post_init__(self):
        name_parts(self.name)
        if not isinstance(self.sha256, str) or not _SHA256.fullmatch(self.sha256):
            raise ValueError(f"{self.name}: sha256 must be 64 lowercase hex digits, got {self.sha256!r}")
        if isinstance(self.size, bool) or not isinstance(self.size, int) or self.size <= 0:
            raise ValueError(f"{self.name}: size must be a positive integer, got {self.size!r}")


def _check_files(files: tuple[PinnedFile, ...], what: str) -> None:
    if not files:
        raise ValueError(f"the {what} pin lists no files")
    names = [file.name for file in files]
    if len(set(names)) != len(names):
        raise ValueError(f"the {what} pin lists a file twice: {sorted({n for n in names if names.count(n) > 1})}")


def _check_base_url(base_url: str, what: str) -> None:
    if not isinstance(base_url, str) or not base_url.startswith("https://") or base_url.endswith("/"):
        raise ValueError(f"the {what} pin's base_url must be an https URL without a trailing slash, got {base_url!r}")


@dataclass(frozen=True)
class RepoePin:
    """The repoe-fork PoE2 export: the game version (the cache folder's name), the commit the files are read at, the files."""

    version: str
    commit: str
    base_url: str
    files: tuple[PinnedFile, ...]

    cache_name = REPOE_CACHE_NAME

    def __post_init__(self):
        if not isinstance(self.version, str) or not is_plain_name(self.version):
            raise ValueError(f"the repoe pin's version is used as a folder name, got {self.version!r}")
        if not isinstance(self.commit, str) or not _COMMIT.fullmatch(self.commit):
            raise ValueError(f"the repoe pin's commit must be 40 lowercase hex digits, got {self.commit!r}")
        _check_base_url(self.base_url, "repoe")
        _check_files(self.files, "repoe")

    @property
    def folder_version(self) -> str:
        return self.version

    def url_for(self, name: str) -> str:
        """Where a pinned file is downloaded from (the repository's `data` folder at the pinned commit)."""
        return f"{self.base_url}/{self.commit}/data/{name}"


@dataclass(frozen=True)
class WeightsPin:
    """The weight table: its source's name, its data patch (the cache folder's name), the date it was published, the files."""

    source: str
    data_patch: str
    date: str
    base_url: str
    files: tuple[PinnedFile, ...]

    cache_name = WEIGHTS_CACHE_NAME

    def __post_init__(self):
        if not isinstance(self.source, str) or not self.source.strip() or self.source != self.source.strip():
            raise ValueError(f"the weights pin's source must be a name without surrounding spaces, got {self.source!r}")
        if not isinstance(self.data_patch, str) or not is_plain_name(self.data_patch):
            raise ValueError(f"the weights pin's data_patch is used as a folder name, got {self.data_patch!r}")
        try:
            date.fromisoformat(self.date)
        except (TypeError, ValueError):
            raise ValueError(f"the weights pin's date must be a date YYYY-MM-DD, got {self.date!r}") from None
        _check_base_url(self.base_url, "weights")
        _check_files(self.files, "weights")

    @property
    def folder_version(self) -> str:
        return self.data_patch

    def url_for(self, name: str) -> str:
        """Where a pinned file is downloaded from (the source's folder of the pinned data patch)."""
        return f"{self.base_url}/{self.data_patch}/{name}"


Source = RepoePin | WeightsPin


@dataclass(frozen=True)
class Pin:
    """Everything PoE2 pins: the game, the repoe-fork export and the weight table."""

    game: str
    repoe: RepoePin
    weights: WeightsPin

    def __post_init__(self):
        if self.game != GAME:
            raise ValueError(f"the pin's game must be {GAME!r}, got {self.game!r}")

    @property
    def sources(self) -> tuple[Source, ...]:
        return (self.repoe, self.weights)


def _files(entries: Any, what: str) -> tuple[PinnedFile, ...]:
    if not isinstance(entries, list) or not all(isinstance(e, dict) and set(e) == {"name", "sha256", "size"} for e in entries):
        raise ValueError(f"the {what} files must be a list of objects with name, sha256 and size")
    return tuple(PinnedFile(entry["name"], entry["sha256"], entry["size"]) for entry in entries)


def pin_from_document(document: Any) -> Pin:
    """A `Pin` from the parsed JSON of a pin file; a document that does not fit raises `ValueError` saying why."""
    if not isinstance(document, dict) or set(document) != {"game", "repoe", "weights"}:
        raise ValueError("it must be an object with game, repoe and weights")
    repoe, weights = document["repoe"], document["weights"]
    if not isinstance(repoe, dict) or set(repoe) != {"version", "commit", "base_url", "files"}:
        raise ValueError("repoe must be an object with version, commit, base_url and files")
    if not isinstance(weights, dict) or set(weights) != {"source", "data_patch", "date", "base_url", "files"}:
        raise ValueError("weights must be an object with source, data_patch, date, base_url and files")
    return Pin(
        game=document["game"],
        repoe=RepoePin(repoe["version"], repoe["commit"], repoe["base_url"], _files(repoe["files"], "repoe")),
        weights=WeightsPin(
            weights["source"], weights["data_patch"], weights["date"], weights["base_url"], _files(weights["files"], "weights")
        ),
    )


def load_pin(path: Path = PIN_FILE) -> Pin:
    """The pin written in `path` (`PIN.json`); a file that cannot be read or does not fit is a `PinFileError` naming it."""
    try:
        document = json.loads(Path(path).read_bytes())
    except (OSError, ValueError, RecursionError) as error:  # ValueError: bad JSON or bad UTF-8
        raise PinFileError(f"the pin file {path} cannot be used: it cannot be read as JSON ({error})") from error
    try:
        return pin_from_document(document)
    except (ValueError, TypeError, AttributeError) as error:
        raise PinFileError(f"the pin file {path} cannot be used: {error}") from error


PIN = load_pin()
