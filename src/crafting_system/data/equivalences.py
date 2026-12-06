"""The game's Mod Equivalencies table: which fire, cold and lightning mods are the same mod of another element (ticket #1872).

The export has no such table (repoe-fork exports no `ModEquivalencies` for PoE1). poedb shows the game's own table, datamined, on
https://poedb.tw/us/Harvest_league ("Mod Equivalencies", columns Fire | Cold | Lightning | Enabled). `mod_equivalencies.json` next to
this module holds it with every cell named by its mod id of the pinned export: one row is `{fire, cold, lightning, enabled}`, a cell
null where the row has no mod of that element. The Harvest swaps read the enabled rows (`harvest_swap.sources_are_mod_equivalencies`).

The file is committed and read offline by `load_equivalences`; `for_data` gives its rows only for the export it was made for, since
the ids of another export may mean other mods. The patch-update skill rebuilds it when the pin moves (`python -m crafting_system.data
equivalences <saved page>`, `build_equivalences`), and a test fails until it has.

A mod in no row is swapped into nothing: the table pairs mods by id, never by tier index, so a tier it leaves out is a tier the game's
table leaves out. Checked for #2222 (`docs/research/2026-12-05-harvest-swap-top-tier.md`): the eleventh local added Fire tier,
`LocalAddedFireDamage11`, Adds (102-140) to (207-242), is in no row of poedb's page (read 2026-12-03, 3.30.0E), spawns in 3.29.3.3 only
on the tag `deepwater_sword` that no base carries, and is not in Craft of Exile's data; every other mod of a kind the rows use that has
no row is a single-element influence mod or rolls nowhere.

How a cell is named. poedb's page shows the mod's text and a hover link `?s=LZ4<base64>`; the base64 is a ten-byte header and the
mod id, XORed with one fixed key. `build_equivalences` learns the key from the cells whose text is the text of exactly one mod of the
export with an id of the cell's length, checks that every such cell agrees with it, then reads each cell's id; a cell whose id is not
a mod of the export, or that the key does not cover, stays empty and its text is listed under `unread`; a row left with fewer than two
mods is dropped.
"""

import base64
import html as html_text
import json
import re
import urllib.parse
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from .errors import DataError
from .model import GameData

EQUIVALENCES_FILE = Path(__file__).with_name("mod_equivalencies.json")
ELEMENTS = ("fire", "cold", "lightning")

Row = tuple[str | None, str | None, str | None]  # the fire, cold and lightning mod of one row, None for an empty cell


class EquivalencesError(DataError):
    """`mod_equivalencies.json` is missing or malformed."""


@dataclass(frozen=True)
class ModEquivalences:
    """The committed table: the export version its ids belong to and its enabled rows, in the table's order."""

    repoe_version: str
    enabled: tuple[Row, ...]
    disabled: tuple[Row, ...]

    def for_data(self, data: GameData) -> tuple[Row, ...]:
        """The enabled rows when `data` is the export the ids were linked in, else none."""
        return self.enabled if data.version == self.repoe_version else ()


@cache
def load_equivalences(path: Path = EQUIVALENCES_FILE) -> ModEquivalences:
    """Read the committed table. Raises `EquivalencesError` for a missing or malformed file."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        enabled: list[Row] = []
        disabled: list[Row] = []
        for entry in document["rows"]:
            row = tuple(entry[element] for element in ELEMENTS)
            if not all(cell is None or (isinstance(cell, str) and cell) for cell in row):
                raise ValueError(f"a cell must be a mod id or null: {entry!r}")
            if sum(cell is not None for cell in row) < 2:
                raise ValueError(f"a row must pair at least two mods: {entry!r}")
            if not isinstance(entry["enabled"], bool):
                raise ValueError(f"enabled must be true or false: {entry!r}")
            (enabled if entry["enabled"] else disabled).append(row)  # type: ignore[arg-type]
        return ModEquivalences(str(document["repoe_version"]), tuple(enabled), tuple(disabled))
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise EquivalencesError(f"{path} is not a valid Mod Equivalencies table: {error}") from error


# --- building it from poedb's page ------------------------------------------------------------------------------------------------

HEADER = 10  # the bytes before the mod id in a hover link


def _cells(page: str) -> list[tuple[list[tuple[str, list[bytes]]], bool]]:
    """The rows of the Mod Equivalencies table of `page`: per row three (text, hover payloads) cells and the Enabled flag."""
    start = page.find('id="ModEquivalencies"')
    if start < 0:
        raise EquivalencesError("the page has no Mod Equivalencies table")
    section = page[start : page.find("</table>", start)]
    rows = []
    for row in re.findall(r"<tr>(.*?)</tr>", section, re.S):
        cells = re.findall(r"<td>(.*?)</td>", row, re.S)
        if len(cells) != 4:
            continue
        parsed = []
        for cell in cells[:3]:
            text = re.sub(r"\s+", " ", html_text.unescape(re.sub(r"<[^>]+>", "", cell))).strip()
            payloads = []
            for token in re.findall(r'data-hover="\?s=([^"]+)"', cell):
                token = urllib.parse.unquote(token)
                if token.startswith("LZ4"):
                    body = token[3:]
                    payloads.append(base64.b64decode(body + "=" * (-len(body) % 4))[HEADER:])
            parsed.append((text, payloads))
        rows.append((parsed, re.sub(r"<[^>]+>", "", cells[3]).strip() == "1"))
    if not rows:
        raise EquivalencesError("the Mod Equivalencies table of the page has no row")
    return rows


def _plain(text: str) -> str:
    return re.sub(r"\s+", "", text.replace("\u2014", "-").replace("\u2013", "-")).lower()


def build_equivalences(page: str, mods: Mapping[str, Any], *, repoe_version: str, read: str, patch_shown: str) -> dict[str, Any]:
    """The document of `mod_equivalencies.json` from poedb's saved Harvest league page and the export's raw `mods`."""
    rows = _cells(page)
    by_text: dict[str, list[bytes]] = defaultdict(list)
    for mod_id, mod in mods.items():
        by_text[_plain(mod.get("text") or "")].append(mod_id.encode())
    key = bytearray()
    for cells, _ in rows:  # the key, from the cells whose text names one mod of the payload's length
        for text, payloads in cells:
            for payload in payloads:
                named = [mod_id for mod_id in by_text.get(_plain(text), []) if len(mod_id) == len(payload)]
                if len(named) != 1:
                    continue
                stream = bytes(a ^ b for a, b in zip(payload, named[0]))
                shared = min(len(key), len(stream))
                if stream[:shared] != key[:shared]:
                    raise EquivalencesError(f"the hover link of {text!r} does not fit the key the other cells give")
                key.extend(stream[shared:])
    if not key:
        raise EquivalencesError("no cell's text names one mod of the export: the key cannot be learned")
    document_rows = []
    unread: list[str] = []
    for cells, enabled in rows:
        ids: list[str | None] = []
        for text, payloads in cells:
            found = [
                plain
                for payload in payloads
                if len(payload) <= len(key) and (plain := bytes(a ^ b for a, b in zip(payload, key)).decode("latin-1")) in mods
            ]
            ids.append(found[0] if found else None)  # a link to a gem or to no mod of the export is no cell
            if payloads and not found:
                unread.append(text)  # a cell with links of which none reads as a mod of the export: named in the file
        if sum(mod_id is not None for mod_id in ids) >= 2:
            document_rows.append(dict(zip(ELEMENTS, ids)) | {"enabled": enabled})
    if not document_rows:
        raise EquivalencesError("no row of the table could be linked to the export")
    return {
        "source": "https://poedb.tw/us/Harvest_league",
        "table": "Mod Equivalencies (columns Fire | Cold | Lightning | Enabled)",
        "read": read,
        "patch_shown": patch_shown,
        "repoe_version": repoe_version,
        "note": NOTE,
        "unread": unread,
        "rows": document_rows,
    }


NOTE = (
    "The game's table of equivalent fire, cold and lightning mods, datamined and shown by poedb. Each cell is named by the mod id of "
    "its hover link (a ten-byte header and the id, XORed with one fixed key, learned from the cells whose text names one mod of the "
    "export). A row with an empty cell pairs two elements only; rows with fewer than two linked mods are left out. Built by "
    "`python -m crafting_system.data equivalences <saved page>` (ticket #1872)."
)


def render_equivalences(document: Mapping[str, Any]) -> str:
    """The file text of `document`: one row per line, so a rebuild's diff reads row by row."""
    head = {key: value for key, value in document.items() if key != "rows"}
    lines = json.dumps(head, indent=1, ensure_ascii=False)[:-2] + ',\n "rows": [\n'
    lines += ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in document["rows"])
    return lines + "\n ]\n}\n"
