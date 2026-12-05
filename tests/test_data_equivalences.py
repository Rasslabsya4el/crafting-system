"""Building `mod_equivalencies.json` from poedb's page (ticket #1872): a hand-made page of two rows, its hover links encoded here.

A hover link is `?s=LZ4` and the base64 of a ten-byte header and the mod id, XORed with one fixed key. The page below encodes the ids
with the key `KEY`; the builder learns it from the cells whose text names one mod of the export (here every cell but the gem link of
the second row's fire cell, which names no mod), and reads each cell back.
"""

import base64
import json

import pytest

from crafting_system.data.equivalences import EquivalencesError, build_equivalences, load_equivalences, render_equivalences

KEY = bytes(range(7, 7 + 64))
HEADER = b"0123456789"
MODS = {
    "FireResist1": {"text": "+(6-11)% to Fire Resistance"},
    "ColdResist1": {"text": "+(6-11)% to Cold Resistance"},
    "LightningResist1": {"text": "+(6-11)% to Lightning Resistance"},
    "FireDot1": {"text": "+(14-18)% to Fire Damage over Time Multiplier"},
    "ColdDot1": {"text": "+(14-18)% to Cold Damage over Time Multiplier"},
}


def link(plain: bytes) -> str:
    coded = bytes(a ^ b for a, b in zip(HEADER + plain, b"\0" * len(HEADER) + KEY))  # the header is sent as is here; the builder skips it
    return f'<i data-hover="?s=LZ4{base64.b64encode(coded).decode().rstrip("=")}"></i>'


def cell(mod_id: str | None, text: str, *extra: bytes) -> str:
    links = "".join(link(e) for e in extra) + (link(mod_id.encode()) if mod_id else "")
    return f"<td>{text.replace('-', '—')} {links}</td>" if mod_id or extra else "<td></td>"


PAGE = (
    '<div id="ModEquivalencies"><table><thead><tr><th>Fire</th><th>Cold</th><th>Lightning</th><th>Enabled</th></tr></thead><tbody>'
    "<tr>" + cell("FireResist1", MODS["FireResist1"]["text"]) + cell("ColdResist1", MODS["ColdResist1"]["text"])
    + cell("LightningResist1", MODS["LightningResist1"]["text"]) + "<td>1</td></tr>"
    "<tr>" + cell("FireDot1", MODS["FireDot1"]["text"], b"SupportedGem::18") + cell("ColdDot1", MODS["ColdDot1"]["text"])
    + cell(None, "") + "<td>0</td></tr>"
    "</tbody></table></div>"
)


def test_the_builder_reads_every_cell_back_and_leaves_a_link_to_no_mod_out():
    document = build_equivalences(PAGE, MODS, repoe_version="9.9.9.9", read="2026-12-03", patch_shown="3.30.0E")
    assert document["rows"] == [
        {"fire": "FireResist1", "cold": "ColdResist1", "lightning": "LightningResist1", "enabled": True},
        {"fire": "FireDot1", "cold": "ColdDot1", "lightning": None, "enabled": False},
    ]
    assert (document["repoe_version"], document["read"], document["patch_shown"]) == ("9.9.9.9", "2026-12-03", "3.30.0E")
    assert document["unread"] == []  # the gem link sits beside a mod link that reads


def test_a_cell_whose_link_names_no_mod_of_the_export_is_listed_as_unread():
    page = PAGE.replace("<td></td>", cell("LightningDot1", "+(14-18)% to Lightning Damage over Time Multiplier"))  # not in MODS
    document = build_equivalences(page, MODS, repoe_version="9.9.9.9", read="2026-12-03", patch_shown="3.30.0E")
    assert document["unread"] == ["+(14—18)% to Lightning Damage over Time Multiplier"]
    assert document["rows"][1]["lightning"] is None


def test_the_rendered_file_loads_back(tmp_path):
    document = build_equivalences(PAGE, MODS, repoe_version="9.9.9.9", read="2026-12-03", patch_shown="3.30.0E")
    path = tmp_path / "table.json"
    path.write_text(render_equivalences(document), encoding="utf-8")
    assert json.loads(path.read_text(encoding="utf-8")) == document
    table = load_equivalences(path)
    assert table.enabled == (("FireResist1", "ColdResist1", "LightningResist1"),) and table.disabled == (("FireDot1", "ColdDot1", None),)


def test_a_link_that_does_not_fit_the_key_stops_the_build():
    wrong = PAGE.replace(link(b"ColdResist1"), link(b"ColdResist1"[:-1] + b"9"))  # the text still names ColdResist1
    with pytest.raises(EquivalencesError, match="does not fit the key"):
        build_equivalences(wrong, MODS, repoe_version="9.9.9.9", read="2026-12-03", patch_shown="3.30.0E")


def test_a_page_without_the_table_is_refused():
    with pytest.raises(EquivalencesError, match="no Mod Equivalencies table"):
        build_equivalences("<html></html>", MODS, repoe_version="9.9.9.9", read="2026-12-03", patch_shown="3.30.0E")


def test_a_row_of_one_mod_is_refused_on_load(tmp_path):
    path = tmp_path / "table.json"
    path.write_text(json.dumps({"repoe_version": "9", "rows": [{"fire": "A", "cold": None, "lightning": None, "enabled": True}]}))
    with pytest.raises(EquivalencesError, match="at least two mods"):
        load_equivalences(path)
