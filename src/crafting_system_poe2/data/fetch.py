"""Download the pinned PoE2 files into the cache and check them against the pin.

Copied from PoE1's `crafting_system.data.fetch` and reworked for two sources (ADR-0066: copy, do not import). Each source has
its own folder, `<cache_dir>/<source cache name>/<version>/` (`repoe-fork-poe2/0.5.5.10/`, `craftofexile-poe2/0.5.5.5/`), never
PoE1's `repoe-fork/`. Nothing is trusted until its size and sha256 match the pin: a download goes into a temporary file in the
destination folder, is hashed while it streams in, is cut off once it passes the pinned size, and only a file that matches is
moved into place (`os.replace`). A failed download leaves no file behind. A file already cached and correct makes no network call.

Requests carry a generic client name and nothing else about who asks.
"""

import hashlib
import http.client
import os
import tempfile
import urllib.request
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

from crafting_system.config import load_config

from .errors import FetchError, HashMismatchError, MissingDataError
from .pin import PIN, Pin, PinnedFile, Source, name_parts

FETCH_COMMAND = "uv run python -m crafting_system_poe2.data fetch"
CHUNK_SIZE = 1024 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; data-client)"  # generic; Craft of Exile's front refuses a bare script name
TIMEOUT_SECONDS = 60

OpenUrl = Callable[[str], AbstractContextManager[BinaryIO]]
Status = Literal["cached", "downloaded", "repaired"]


@dataclass(frozen=True)
class FetchResult:
    """What `fetch` did with one file: `cached` (already there and correct, no network call), `downloaded`, or `repaired`
    (the cached file was wrong and was downloaded again)."""

    source: str
    name: str
    status: Status
    sha256: str
    size: int


def default_open_url(url: str) -> AbstractContextManager[BinaryIO]:
    """Open `url` for reading bytes; the real network lives only here."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)


def cache_root(cache_dir: Path | None = None) -> Path:
    """The cache directory: `cache_dir`, or the configured one (`CRAFTING_CACHE_DIR`, ADR-0014)."""
    return Path(cache_dir) if cache_dir is not None else load_config().cache_dir


def cache_folder(source: Source, cache_dir: Path | None = None) -> Path:
    """Where the files of one pinned source are cached."""
    return cache_root(cache_dir) / source.cache_name / source.folder_version


def cached_path(source: Source, pinned: PinnedFile, cache_dir: Path | None = None) -> Path:
    return cache_folder(source, cache_dir).joinpath(*name_parts(pinned.name))


def fetch(pin: Pin = PIN, cache_dir: Path | None = None, *, open_url: OpenUrl | None = None) -> tuple[FetchResult, ...]:
    """Make the cache hold every pinned file of both sources, downloading only what is missing or wrong.

    Raises `HashMismatchError` when a download is not the pinned file (nothing is kept) and `FetchError` when the network or
    the disk fails.
    """
    results: list[FetchResult] = []
    for source in pin.sources:
        results.extend(fetch_source(source, cache_dir, open_url=open_url))
    return tuple(results)


def fetch_source(source: Source, cache_dir: Path | None = None, *, open_url: OpenUrl | None = None) -> tuple[FetchResult, ...]:
    """`fetch` for one source."""
    if open_url is None:
        open_url = default_open_url
    results = []
    for pinned in source.files:
        target = cached_path(source, pinned, cache_dir)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise FetchError(
                f"could not create the cache folder {target.parent} (is there a file with that name in the way?): {error}"
            ) from error
        existed = target.is_file()
        if existed and _hash_file(target) == (pinned.size, pinned.sha256):
            results.append(FetchResult(source.cache_name, pinned.name, "cached", pinned.sha256, pinned.size))
            continue
        _download(source.url_for(pinned.name), pinned, target, open_url)
        status: Status = "repaired" if existed else "downloaded"
        results.append(FetchResult(source.cache_name, pinned.name, status, pinned.sha256, pinned.size))
    return tuple(results)


def verify_cache(pin: Pin = PIN, cache_dir: Path | None = None) -> None:
    """Re-hash every cached file; raises `MissingDataError`, `HashMismatchError` or `FetchError`, else returns."""
    for source in pin.sources:
        _require_present(source, cache_dir)
        for pinned in source.files:
            path = cached_path(source, pinned, cache_dir)
            size, digest = _hash_file(path)
            if (size, digest) != (pinned.size, pinned.sha256):
                raise _cache_mismatch(pinned, path, size, digest)


def read_verified_files(source: Source, cache_dir: Path | None = None) -> dict[str, bytes]:
    """The bytes of every cached file of one source, each checked against the pin (offline: no network is opened).

    The check runs on the very bytes returned, so a file cannot change between check and use.
    """
    _require_present(source, cache_dir)
    contents = {}
    for pinned in source.files:
        path = cached_path(source, pinned, cache_dir)
        try:
            data = path.read_bytes()
        except OSError as error:
            raise _unreadable(path, error) from error
        digest = hashlib.sha256(data).hexdigest()
        if (len(data), digest) != (pinned.size, pinned.sha256):
            raise _cache_mismatch(pinned, path, len(data), digest)
        contents[pinned.name] = data
    return contents


def _require_present(source: Source, cache_dir: Path | None) -> None:
    missing = [pinned.name for pinned in source.files if not cached_path(source, pinned, cache_dir).is_file()]
    if missing:
        raise MissingDataError(
            f"not in the cache folder {cache_folder(source, cache_dir)}: {', '.join(missing)}. "
            f"Run `{FETCH_COMMAND}` to download the pinned data."
        )


def _cache_mismatch(pinned: PinnedFile, path: Path, size: int, digest: str) -> HashMismatchError:
    return HashMismatchError(
        f"{pinned.name}: the cached file {path} does not match the pin: "
        f"expected sha256 {pinned.sha256} ({pinned.size} bytes), actual sha256 {digest} ({size} bytes). "
        f"Delete it and run `{FETCH_COMMAND}` to download it again."
    )


def _hash_file(path: Path) -> tuple[int, str]:
    """(size, sha256 hex) of a file, read in chunks; an unreadable file raises `FetchError`."""
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(CHUNK_SIZE):
                size += len(chunk)
                digest.update(chunk)
    except OSError as error:
        raise _unreadable(path, error) from error
    return size, digest.hexdigest()


def _unreadable(path: Path, error: OSError) -> FetchError:
    return FetchError(f"could not read the cached file {path}: {error}. Check that it is not open in another program, then retry.")


def _download(url: str, pinned: PinnedFile, target: Path, open_url: OpenUrl) -> None:
    """Stream `url` into a temporary file next to `target`, check it against the pin, and move it into place."""

    def mismatch(actual: str) -> HashMismatchError:
        return HashMismatchError(
            f"{pinned.name}: the download from {url} is not the pinned file: "
            f"expected {pinned.size} bytes with sha256 {pinned.sha256}, got {actual}. The download was thrown away; nothing was kept."
        )

    descriptor, temp_name = tempfile.mkstemp(dir=target.parent, prefix=f"{target.name}.", suffix=".part")
    temp = Path(temp_name)
    try:
        digest = hashlib.sha256()
        received = 0
        with os.fdopen(descriptor, "wb") as out:
            try:
                with open_url(url) as response:
                    while chunk := response.read(CHUNK_SIZE):
                        received += len(chunk)
                        if received > pinned.size:
                            raise mismatch(f"more than {pinned.size} bytes")
                        digest.update(chunk)
                        out.write(chunk)
            except (OSError, http.client.HTTPException) as error:
                raise FetchError(f"could not download {url}: {error}") from error
        if received != pinned.size or digest.hexdigest() != pinned.sha256:
            raise mismatch(f"{received} bytes with sha256 {digest.hexdigest()}")
        try:
            os.chmod(temp, 0o644)  # mkstemp makes 0600; a cache file is plain data others may read
            os.replace(temp, target)
        except OSError as error:
            raise FetchError(
                f"could not store {pinned.name} (from {url}) as {target}: {error}. "
                "Another fetch may be running, or the file may be open in another program; close it and retry."
            ) from error
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
