"""PoE2 prices (ADR-0007, #1838): the price file in Exalted Orbs, the craft goods' price names, and the poe.ninja fetcher.

- `price_file`: the dated snapshot of one league, unit Exalted Orb with the Divine and Chaos rates recorded; goods with no price
  stand in `absent` with their reason, never at zero.
- `price_names`: the goods a craft uses, by kind, from the data file `craft_goods.json` (a new patch edits the file, not the code).
- `poe_ninja`: poe.ninja's PoE2 exchange overviews, read through an opener given as an argument, into a price file.
- `trade_bases`: normal base prices (`PriceFile.bases`, by name and item level) from recorded trade-site searches (#1876); the
  trade client that would fetch them is #1892.
- `python -m crafting_system_poe2.prices fetch|build`: the command line.

Copied from PoE1's `crafting_system.prices`, never imported (ADR-0066).
"""
