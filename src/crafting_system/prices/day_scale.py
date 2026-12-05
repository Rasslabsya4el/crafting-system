"""A price read on another day than the price file's, brought to the file's scale by the Divine Orb (#2262, OR-7, OR-8).

Every price of a file is in Chaos, but the Chaos of two days is not the same money: in Allflame the Divine Orb was 176.6 Chaos on
2026-07-31 (week one, the snapshot the tests stay on) and 516.2 Chaos on 2026-11-10, so a start item read at 43.8 Chaos on the later day is
43.8 x 176.6 / 516.2 = 15.0 Chaos beside the snapshot's currency. The rule, one for every price:

    on the file's scale = the figure read x the file's `chaos_per_divine` / the Divine Orb's price on the reading's league and day

**The measure is the Divine Orb**: it is the money items are priced in beside Chaos, the file already holds it as its unit
(`chaos_per_divine`), and it is the deepest market of any day (86,466 units traded on 2026-07-31), one reading per league and day with
nothing chosen by hand. It is the rule R17's hand-set start already used (1,557 Chaos x 176.6 / 516.2). A bulk stand-in the snapshot built
from a later reading is already scaled by how far its own kind of item rose (`week_snapshot._drift`, #860: currencies, essences and fossils
moved very unevenly over the league, so their stand-ins are measured against their kind); such an entry records its divisor (`divided_by`)
and is not scaled again. A row the vendor upgrade recipe wrote is a third of its anchor and carries its anchor's day, so it is scaled as
its anchor is (never where the anchor is such a stand-in); an estimate (OR-23) is a number set by hand for the economy and day it names.

The Divine Orb's price on another day is data of the file (`PriceFile.divine_readings`). A price of a league and day with no reading there
is kept as read, and `price_marks` still says it is of another day. The entry keeps the figure read (`PriceEntry.scaled`), the page says the
day, the measure and both figures in one line (`scale_words`), and writing the file writes the figure read, so a saved file is never scaled
twice. Pure: no I/O, no clock.
"""

from dataclasses import replace

from .price_file import DIVINE_ORB, DayScale, DivineReading, PriceEntry, PriceFile
from .price_names import canonical_price_name
from .provenance import ESTIMATE, RECIPE

__all__ = ["as_read", "carried_readings", "on_file_scale", "reading_day", "scale_words"]

ALREADY_SCALED = "divided_by"  # a snapshot's bulk stand-in, divided by its kind's rise (#860): already on the file's scale


def reading_day(entry: PriceEntry, league: str) -> tuple[str, str] | None:
    """The league and day `entry` was read on: its recorded provenance's, else its detail's (the file's league when the detail names
    none); None when neither says a day."""
    if entry.provenance is not None:
        return entry.provenance.league, entry.provenance.date
    detail = entry.detail or {}
    day = detail.get("date")
    if not isinstance(day, str):
        return None
    where = detail.get("league")
    return (where if isinstance(where, str) else league), day


def as_read(entry: PriceEntry) -> PriceEntry:
    """`entry` at the figure it was read at: a scaled entry loses its scaling, any other is itself."""
    return entry if entry.scaled is None else replace(entry, chaos=entry.scaled.read_chaos, scaled=None)


def _scaled(entry: PriceEntry, price_file: PriceFile, readings: dict[tuple[str, str], float]) -> PriceEntry:
    entry = as_read(entry)
    if ALREADY_SCALED in (entry.detail or {}):
        return entry
    if entry.provenance is not None and entry.provenance.kind == ESTIMATE:
        return entry  # an estimate is set by hand for the economy and day it names (OR-23), and says so
    if entry.source == RECIPE or (entry.provenance is not None and entry.provenance.kind == RECIPE):
        # a third of its anchor (`essence_recipe`), dated with the anchor's day: it follows its anchor, so it is scaled as the anchor is,
        # and not where the anchor is a stand-in its kind's rise already scaled (#860)
        anchor = price_file.prices.get(str((entry.detail or {}).get("anchor")))
        if anchor is None or ALREADY_SCALED in (anchor.detail or {}):
            return entry
    read_on = reading_day(entry, price_file.league)
    file_day = price_file.fetched_at.date().isoformat()
    if read_on is None or read_on == (price_file.league, file_day) or read_on not in readings:
        return entry
    then, now = readings[read_on], price_file.chaos_per_divine
    scale = DayScale(entry.chaos, read_on[0], read_on[1], then, now, file_day)
    return replace(entry, chaos=entry.chaos * now / then, scaled=scale)


def on_file_scale(price_file: PriceFile) -> PriceFile:
    """`price_file` with every price of another league and day that its `divine_readings` cover brought to the file's scale (the module
    docstring); the Divine Orb's own row and the Chaos Orb are the measure and the unit, never scaled. Each price is taken from the figure
    it was read at, so the rule may be applied again after anything that changes the file's measure, its readings or its day (a hand price
    of the Divine Orb, a refresh that keeps older entries): it never scales twice. The file itself when it has no reading and no scaled price."""
    if not price_file.divine_readings and not any(entry.scaled for entry in (*price_file.prices.values(), *price_file.ninja.values())):
        return price_file
    readings = {(each.league, each.date): each.chaos_per_divine for each in price_file.divine_readings}
    fixed = {canonical_price_name(DIVINE_ORB), "Chaos Orb"}

    def scaled(entries: dict[str, PriceEntry]) -> dict[str, PriceEntry]:
        return {name: entry if name in fixed else _scaled(entry, price_file, readings) for name, entry in entries.items()}

    return replace(price_file, prices=scaled(price_file.prices), ninja=scaled(price_file.ninja))


def carried_readings(old: PriceFile | None, new: PriceFile) -> tuple[DivineReading, ...]:
    """The Divine Orb readings a refresh `new` keeps from the file it replaces, `old`, so a price `old` held and `new` keeps is still measured:
    `old`'s readings of other days and its own day's `chaos_per_divine` (the ordinary week-to-week refresh), then `new`'s own (they win),
    never one of `new`'s own league and day, which is its `chaos_per_divine`. `new`'s readings alone when `old` is None or of another league."""
    found: dict[tuple[str, str], DivineReading] = {}
    if old is not None and old.league == new.league:
        found.update({(each.league, each.date): each for each in old.divine_readings})
        own = old.fetched_at.date().isoformat()
        found[(old.league, own)] = DivineReading(old.league, own, old.chaos_per_divine, "the Divine Orb of the price file this one refreshed")
    found.update({(each.league, each.date): each for each in new.divine_readings})
    found.pop((new.league, new.fetched_at.date().isoformat()), None)
    return tuple(found.values())


def scale_words(scale: DayScale, file_league: str, chaos: float) -> str:
    """The one line a page says of a price brought to the file's scale: the day it was read, the figure read, the measure on both days and
    the figure used. "price read on 2026-11-10 at 43.8 Chaos, brought to the other prices' day (2026-07-31) by the Divine Orb (516.2 Chaos
    then, 176.6 Chaos on 2026-07-31): 15 Chaos"."""
    from .price_marks import chaos_text  # noqa: PLC0415  (that module reads this one)

    where = "" if scale.league == file_league else f" in {scale.league}"
    return (
        f"price read{where} on {scale.date} at {chaos_text(scale.read_chaos)} Chaos, brought to the other prices' day ({scale.file_date})"
        f" by the {DIVINE_ORB} ({_figure(scale.measure_then)} Chaos then, {_figure(scale.measure_now)} Chaos on {scale.file_date}):"
        f" {chaos_text(chaos)} Chaos"
    )


def _figure(chaos: float) -> str:
    """A Divine Orb's price as the file holds it, to one decimal ("516.2", "300")."""
    return f"{chaos:,.1f}".removesuffix(".0")
