"""Errors of the PoE2 data layer (copied from PoE1's `crafting_system.data.errors`, ADR-0066: copy, do not import).

Every failure the layer raises on purpose is a `DataError`, so a command line can catch one class, print the message and exit,
while a plain bug still shows a traceback.
"""


class DataError(Exception):
    """Base of every error the PoE2 data layer raises on purpose."""


class HashMismatchError(DataError):
    """A file's size or sha256 differs from the pin: the data is not the pinned version."""


class MissingDataError(DataError):
    """A pinned file is not in the cache folder (fetch has not run yet)."""


class FetchError(DataError):
    """The network or the disk failed while fetching, storing or reading a cached pinned file."""


class RawFormatError(DataError):
    """A raw record (repoe-fork or Craft of Exile) does not have the shape the normalizer relies on."""


class PinFileError(DataError):
    """The pin file `PIN.json` cannot be read or does not fit."""
