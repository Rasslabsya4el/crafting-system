"""THE merge rule of the flat board (dispatcher 2026-11-28, from the decision-class measurement `handoff-board-classes.md`, V3 + V5).

A card is (action, look). The look of one item is what a player reads off it that the plan acts on:
  rarity, unopened, the offer, the imprints (each drawn as the item it restores: rarity, named rows, random count per side),
  the rows that matter, by key: a wanted mod at its asked tier, a fractured, crafted, metamod, veiled or essence-only mod,
  and per side the number of every other filled slot ("N рандомных").
A wanted family BELOW its tier is a random mod, except the below-tier rows the plan acts on (`pick_below`: named one key at a time while
naming it takes at least PICK_MIN of the craft's visits out of "same look, different action"; drawn as itself with its reason).
A random mod keeps its attack/caster tag only on an item whose own action, or one of whose next items' action, is a metamod or a bench
lock (`is_lock`): there the tag decides what the lock does.
Variant (a) `count merge` (V5): classes of one action and one set of named rows that differ only in their random counts merge when their
next-class tables agree within P_TOL (each destination) and their cost to finish within V_TOL (relative); the card then draws
"рандомный … или пусто" rows. Variant (b), the default: counts are kept apart (no row reads "или пусто" because of a merge).
Chances on a card are the visit-weighted means of its members' tables (build.tables).

Used by build.py (the rows) and check.py (the invariants M1-M4 on the board's `views`).
"""
from __future__ import annotations

import re
from collections import defaultdict

MATTER_SOURCES = ("fractured", "crafted", "metamod", "veiled", "essence")
PICK_MIN = 0.001   # a below-tier row is named when naming it takes this share of the visits out of same-look-different-action
P_TOL = 0.01       # V5: next-class chances within 1 point
V_TOL = 0.01       # V5: cost to finish within 1%
SAME_LOOK_BOUND = 0.005  # M3: visits of a look the plan treats with another action than its main one, at most 0.5% of the craft's visits
                         # (measurement: the largest left after the V3 pick was R06 0.41%, R13 0.28%; all others <= 0.08%)
_LOCK = re.compile(r"Cannot|metamod", re.I)


def is_lock(label: str | None) -> bool:
    """a metamod (Beastcraft ... add a metamod) or a bench lock ("Cannot roll Attack Modifiers", "Prefixes Cannot Be Changed", ...)"""
    return bool(label) and bool(_LOCK.search(label))


def is_below(x: dict) -> bool:
    return bool(x.get("wanted")) and not x["any"] and (x.get("tier") or {}).get("tag") == "below" and x.get("source") is None


def matters(x: dict, below: set) -> bool:
    """a row the look names (the rest of the filled slots are counted as random)"""
    if x["text"] == "empty":
        return False
    if x.get("source") in MATTER_SOURCES and not (x["any"] and x.get("source") != "fractured"):
        return True
    if x["any"]:
        return False
    if x.get("wanted"):
        return (x.get("tier") or {}).get("tag") != "below" or x["key"] in below
    return False


def strip_tag(key: str) -> str:
    return key.split("|tag=")[0]


def apply(r: dict, below: set, keep_tag: bool) -> dict:
    """the state's rows as the card draws them by the rule: an unnamed below-tier row is a random mod (its game text kept in `family`), a
    random mod's attack/caster tag only where a lock follows"""
    out = dict(r)
    for side in ("prefix", "suffix"):
        rs = []
        for x in r[side]:
            if is_below(x) and x["key"] not in below:
                x = dict(x, text="any mod", any=True, wanted=False, family=x["text"], tier={"tag": "", "roll_min": None, "essence": None},
                         key=f"{side}|any mod||")
            elif is_below(x):
                x = dict(x, below_named=True)
            if not keep_tag and x.get("tag"):
                x = {k: v for k, v in x.items() if k != "tag"}
                x["key"] = strip_tag(x["key"])
            rs.append(x)
        rs.sort(key=lambda x: (x["text"] == "empty", x["any"] and x["text"] != "empty", x.get("source") in ("crafted", "metamod")))
        out[side] = rs
    return out


def imprint_key(rows: dict, rarity: str) -> str:
    """an imprint as the item it restores: rarity, its rows at tier / with a source by key, and one 'any mod' key per other filled slot"""
    parts = [f"rarity|{rarity}"]
    for side in ("prefix", "suffix"):
        rnd = 0
        for x in rows[side]:
            if x["text"] == "empty":
                continue
            if matters(x, set()):
                parts.append(strip_tag(x["key"]))
            else:
                rnd += 1
        parts += [f"{side}|any mod||"] * rnd
    return " + ".join(parts)


def look_parts(r: dict, below: set):
    """(named prefix keys, named suffix keys, random counts per side) of a row set by the rule (tags out of the keys)"""
    named, counts = [], []
    for side in ("prefix", "suffix"):
        nm = sorted(strip_tag(x["key"]) for x in r[side] if matters(x, below))
        named.append(tuple(nm))
        counts.append(sum(1 for x in r[side] if x["text"] != "empty") - len(nm))
    return named[0], named[1], tuple(counts)


def pick_below(entries: dict, total: float) -> tuple[set, list]:
    """V3's greedy pick. entries: {(action, base, fixedP, fixedS, belowP, belowS, filledP, filledS): visits}, base = rarity/unopened/offer/
    imprints. Names the below-tier key that lowers the same-look-different-action share most, while it lowers it by PICK_MIN or more."""
    cands = set()
    for e in entries:
        cands.update(e[4]); cands.update(e[5])

    def minority(B):
        by = defaultdict(lambda: defaultdict(float))
        for (a, base, fp, fs, bp, bs, np_, ns), wt in entries.items():
            p = tuple(sorted(fp + tuple(k for k in bp if k in B)))
            s = tuple(sorted(fs + tuple(k for k in bs if k in B)))
            by[(base, p, s, np_ - len(p), ns - len(s))][a] += wt
        return sum(sum(v.values()) - max(v.values()) for v in by.values()) / max(total, 1e-300)

    B: set = set()
    cur = minority(B)
    log = [("none", cur)]
    while True:
        best = None
        for c in sorted(cands - B):
            v = minority(B | {c})
            if best is None or v < best[1]:
                best = (c, v)
        if best is None or cur - best[1] < PICK_MIN:
            break
        B.add(best[0])
        cur = best[1]
        log.append(best)
    return B, log


def view_look(v: dict, with_counts: bool = True) -> tuple:
    """the look of one board view (an item behind a card: keys without tags, empty slots left out); a key's below-tier row is named only
    where the board drew it (the view holds it by its own key, not 'any mod')"""
    named, counts = [], []
    for side in ("prefix", "suffix"):
        ks = v[side]
        nm = sorted(k for k in ks if not k.split("|")[1].startswith("any mod") or k.split("|")[3:4] == ["fractured"])
        named.append(tuple(nm))
        counts.append((len(ks) - len(nm), tuple(sorted(k.split("|tag=")[1] for k in ks if "|tag=" in k))))  # random count, its kept tags
    base = (v["rarity"], bool(v.get("unopened")), tuple(v.get("offer") or ()), v.get("imprints", 0), tuple(v.get("imprint_of") or ()), named[0], named[1])
    return base + ((tuple(counts),) if with_counts else ())
