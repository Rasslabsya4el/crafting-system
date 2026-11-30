"""craftboard/1: the board model of one craft, from a finished plan (read only, no planning). Moved from the scratch pipeline (#1818).

`build_board(plan, data, craft)` gives the board as a dict (the page's data, `board.json`); the capped form only: at most `CARD_CAP` cards,
the rare outcomes folded into each step's window. General rules only: no mod name, base name or craft id decides anything here. The item rows
are the route page's own (`card_of_states` with the page's `StateReader`), the numbers the page's own flow solve (`solved_flow`), the chain
read through its shared kernels (never a per-state copy of them, #1478)."""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from crafting_system.abstraction._kinds import kind_tags
from crafting_system.actions import ANY_RARE_CREATURE, RECIPE_BEASTS, drawable_mod_ids, forced_mod_id
from crafting_system.cli import (
    ANY_MOD,
    ANY_OR_EMPTY,
    EMPTY,
    EXACT,
    FAMILY_TYPE_TEXT,
    PROVED_WITHIN,
    SIDES,
    card_of_states,
    card_of_target,
    chain_of_plan,
    essence_notes,
    mod_text,
    proof_of,
)
from crafting_system.cli import StateReader as _StateReader
from crafting_system.cli import row_marks as _marks
from crafting_system.cli import slot_capacity as _capacity
from crafting_system.cli import solved_flow as _solved
from crafting_system.cli import tier_note as _tier_note
from crafting_system.items import Rarity, Side

from . import _finish as finish
from . import _merge as MR  # THE merge rule
from ._words import V as VOCAB
from ._words import short as short_text  # a mod's name without its figures, to tell a family's mods apart

TOL = 0.02  # two groups of states are one item only when their outcome tables differ by less than this (L1)
DRAW_VISITS = 0.005  # an item has its own card when a craft holds it at least this often (per craft); else it is folded
LOOK_P = 0.15  # two outcomes of one step this close in chance (relative) and of one shape are look-alikes (drawn or folded together)
MAX_ITEMS = 30  # at most this many cards: the main way from the start to the goal, then the likeliest outcomes of drawn steps; the rest folded
ROWS_PER_STEP = 5  # = finish.K_ROWS - 1 (a step with more rows shows K_ROWS - 1 and "прочее")
MAX_SPINE_ITEMS = max(41, MAX_ITEMS)  # 45 cards at most in the end (CARD_CAP): the way to the goal and the finish cards come after  # the cards the spine's outcomes may need (see the coverage loop)
COVER_FULL = 0.99  # then, while the budget lasts, this share
FWD_MIN = 0.01  # an outcome that brings the item closer to done with at least this chance per use gets its card (budget allowing)
FWD_FLOW = 0.05  # ... or that a craft takes at least this many times on average (a rare hit of a step used thousands of times)
COVER = 0.9  # a drawn step draws its likeliest outcomes until this share of its uses lands on cards, "again" or the goal (budget allowing)
OWN_CARDS = 3  # at most this many outcome items get their own card beside a step's list
TWIN_FLOW = 0.0  # a look-alike is drawn with its drawn twin when a craft takes it at least this often (0.005 and 0.02 changed nothing on R06 R13 R24)
CARD_CAP = 45  # no board has more cards than this (the audit's limit; dispatcher 2026-11-25)
FOLD_ROW = 0.05  # K: the fold line on a drawn step's row (= FOLD_PER_STEP, the I8 line): a row this likely per use is no rare outcome
FOLD_SHARE = 0.01  # K: ... nor an item holding this share of the plan's actions (visits) or of its cost
BIG_ROW = 0.20  # a row of a drawn step this likely per use always lands on a drawn card (the card budget yields)
FOLD_PER_STEP = 0.05 # a folded bucket above this share of its step's uses is reported (I8)



# --- action kinds: one table (vocab `action_kinds`), matched on the planner's label in order ------------------------------------------

KINDS = [(re.compile(entry["label"]), entry) for entry in VOCAB["action_kinds"]]


def action_kind(label: str) -> tuple[str, str]:
    """(kind, game name) of a planner label, by the first entry of the kind table whose pattern matches; the game name is the entry's
    `game_name` with `{1}` the pattern's first group."""
    for pattern, entry in KINDS:
        found = pattern.fullmatch(label)
        if found:
            name = entry["game_name"]
            for i, group in enumerate(found.groups(), 1):
                name = name.replace("{%d}" % i, group or "")
            return entry["kind"], name.strip()
    return "other", label


def craft_name(label: str) -> str:
    """the craft as a step title names it (words.step_name): a bench craft with its mod ("Crafting Bench: Armour (ремесленный)"), a bench
    removal by its action words; else the game name (agent 19: folded rows said "затем Crafting Bench" with no craft)"""
    kind, name = action_kind(label)
    if re.fullmatch(r"Beastcraft (.+?) \(add a metamod\)", label or ""):  # a folded row names the Matron's craft as its step does
        bw = beast_words(label, name)
        return bw + ": " + name.split(": ", 1)[1] if ": " in name else bw
    if kind == "bench":
        m_ = re.fullmatch(r"Bench craft (.+)", label)
        if m_ and any(w_ in m_.group(1) for w_ in ("Cannot Be Changed", "Cannot roll", "Can have up to")):  # (d) one word per thing: a bench metamod is "(метамод)" in rows as on cards
            return f"{name}: {m_.group(1)} ({VOCAB['source']['metamod']})"
        return f"{name}: {short_text(m_.group(1))} ({VOCAB['source']['crafted']})" if m_ else name
    if kind in VOCAB["action"]:
        return VOCAB["action"][kind] + (f" ({name})" if name else "")
    return name or kind


def beast_words(label: str, game: str) -> str:
    """2026-11-30 (R06/R11 readers: a beast craft named no beast): a Bestiary recipe says the beasts one use consumes, from the game rule
    `beastcraft.recipe_beasts` (its key is the recipe's words, "Add Prefix Remove Suffix" -> add_prefix_remove_suffix)"""
    m_ = re.fullmatch(r"Beastcraft (Add \w+ Remove \w+)", label or "")
    meta = re.fullmatch(r"Beastcraft (.+?) \(add a metamod\)", label or "")
    if not m_ and not meta:
        return game
    try:
        rec = RECIPE_BEASTS.value.get(m_.group(1).lower().replace(" ", "_") if m_ else VOCAB["beast"]["metamod_recipe"])
    except Exception:
        rec = None
    if not rec:
        return game
    parts = [(VOCAB["beast"]["rare"].format(n=n) if name == ANY_RARE_CREATURE else f"{name} ×{n}") for name, n in rec.items()]
    if meta:  # R24/R04 readers: the Matron step named no beast craft (2026-11-30)
        return f"Beastcrafting ({VOCAB['beast']['uses']} {' + '.join(parts)})"  # the metamod it adds follows in the title
    return f"{game} ({VOCAB['beast']['uses']} {' + '.join(parts)})"


REROLL_KINDS = {entry["kind"] for entry in VOCAB["action_kinds"] if entry.get("reroll")}


# --- rows -------------------------------------------------------------------------------------------------------------------------------

_TIER = re.compile(r"^T(\d+)(?: or better| (?:to|or) T(\d+))?$")  # "T1 or T2": the page's form since #1709 (was "T1 to T2")


def tier_of(note: str) -> dict:
    """The page's tier note ("T2", "T2 or better", "T1 to T3", "any tier", "tier too low", "roll 12 or more", "Shrieking essence", "crafted")
    as a structured tag; nothing of the note's English reaches the reader."""
    out = {"tag": "", "roll_min": None, "essence": None}
    for part in [p.strip() for p in note.split(",") if p.strip()]:
        found = _TIER.match(part)
        if found:
            low, high = found.group(1), found.group(2)
            out["tag"] = f"T{low}" if not high and "better" not in part else (f"T{low}+" if "better" in part else f"T{low}-T{high}")
            if high:
                out["tag"] = f"T{low}-T{high}"
        elif part == "any tier":
            out["tag"] = "any"
        elif part.startswith("tier too low") or part.startswith("a lower tier than asked") or part.startswith("below roll"):  # LOWER_TIER since #1709
            out["tag"] = "below"
            rolls = re.findall(r"\d+", part.split("below roll", 1)[1]) if "below roll" in part else []
            if rolls:
                out["roll_min"] = [int(r) for r in rolls]
        elif part.startswith("rolled "):  # "T1, rolled 10 or 11" (main since #1709): the asked tier rolled under the asked value; was "below roll 12"
            out["tag"] = "below"
            out["roll_min"] = [int(r) for r in re.findall(r"\d+", part)]
            out["rolled"] = [int(r) for r in re.findall(r"\d+", part)] if " or " in part or re.fullmatch(r"rolled \d+", part) else None
            out["rolled_words"] = part[len("rolled "):]
        elif part.startswith("roll"):
            out["roll_min"] = [int(r) for r in re.findall(r"\d+", part)]
        elif part.startswith("from the Essence of ") or part.startswith("Essence of "):
            part = part[len("from the "):] if part.startswith("from the ") else part
            out["essence"] = part
            out["tag"] = out["tag"] or "essence"
        elif part.endswith(" essence") or " essence or " in part:
            out["essence"] = part.split(" essence")[0]
            out["tag"] = out["tag"] or "essence"
        elif part in ("crafted", "essence only", "any of") or part.startswith("to hold "):
            pass  # "to hold the other crafted mods": a metamod's purpose, said by its step, not a tier
        elif re.match(r"^[A-Z][\w ]+: ", part):
            # a "one of" row's note per member ("Fire Resistance: T1; Cold Resistance", "Lightning Resistance: from the Deafening …",
            # main since #1709): the members' tier where one, the essence where one gives a member
            ts = sorted(set(re.findall(r"\bT(\d+)\b", part)))
            if len(ts) == 1 and not out["tag"]:
                out["tag"] = f"T{ts[0]}"
            if "from the " in part:
                out["essence"] = part.split("from the ", 1)[1]
        else:
            out["tag"] = out["tag"] or "?" + part  # caught by the lint (a note the table does not know)
    return out


class Rows:
    """Converts the page's slots into board rows; knows which crafted mods are metamods (a stat of item generation) from the game data."""

    def __init__(self, data):
        self.data = data
        self.meta_texts = {
            mod_text(mod) for mod in data.mods.values() if mod.domain == "crafted" and any(s.id.startswith("item_generation_") for s in mod.stats)
        }

    ordinary: dict = {}  # an ordinary mod's text -> its tier on this base at this item level (set_base)

    def set_base(self, base_id: str, ilvl: int):
        """A mod an essence gives that the base also rolls from its ordinary pool has an ordinary tier: the board says that tier, not
        "эссенция" (agent 7, NOTES 10: R13's Wrath (46-48)% is Lightning Resistance T1 on a belt; "[эссенция]" read as a rarer tier)."""
        self.ordinary = ordinary_tiers(self.data, base_id, ilvl)

    def row(self, slot, side: str) -> dict:
        marks = set(slot.marks)
        if slot.tone == "empty":
            source, text = None, "empty"
        else:
            text = slot.text
            source = None
            if "fractured" in marks:
                source = "fractured"
            elif slot.tone == "crafted" or "crafted" in marks:
                source = "metamod" if text in self.meta_texts else "crafted"
            elif "veiled" in marks:
                source = "veiled"
            elif "essence only" in marks:
                source = "essence"
        any_ = slot.tone in ("any", "empty")
        tier = tier_of(slot.note or "")
        if tier["tag"] == "essence" and text in self.ordinary:
            tier = dict(tier, tag=f"T{self.ordinary[text]}")
        r = {"side": side, "text": text, "tier": tier, "source": source, "wanted": slot.tone == "wanted" or (tier["tag"] == "below"), "any": any_}
        r["key"] = "|".join((side, text, tier["tag"], source or ""))
        return r


_NUM = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|(?<![\w.])(-?\d+(?:\.\d+)?)(?![\w.])")


def union_text(texts: list[str]) -> str | None:
    """One text for several tiers of one mod line: each figure the union of the tiers' ranges ("(80-100)% increased Evasion Rating");
    None when the texts do not share one shape."""
    shapes, nums = set(), []
    for t in texts:
        shapes.add(_NUM.sub("{}", t))
        row = []
        for m_ in _NUM.finditer(t):
            if m_.group(3) is not None:
                v = float(m_.group(3)); row.append((v, v))
            else:
                a, b = float(m_.group(1)), float(m_.group(2)); row.append((min(a, b), max(a, b)))
        nums.append(row)
    if len(shapes) != 1 or not nums or len({len(r) for r in nums}) != 1:
        return None
    shape = shapes.pop()
    parts = []
    for i in range(len(nums[0])):
        lo = min(r[i][0] for r in nums); hi = max(r[i][1] for r in nums)
        f = lambda x: str(int(x)) if x == int(x) else str(x)
        parts.append(f(lo) if lo == hi else f"({f(lo)}-{f(hi)})")
    return shape.format(*parts)


class Ranges:
    """The figures of a wanted line that stands for several tiers ("+# to maximum Life · T2 or better" -> "+(90-114) to maximum Life"), and
    of a below-tier line (the tiers under the asked one): the union of the tiers the line stands for, from the game data, by the page's own
    choice of mods for a leaf (`_leaf_slot`'s candidates)."""

    def __init__(self, data, ab, reader):
        from crafting_system.items.words import mod_text as words
        self.map = {}
        dom = data.base_items[ab.base_id].domain
        for i, leaf in enumerate(ab.goal.leaves):
            try:
                _, text, _ = reader.leaf(i)
            except ValueError:
                continue
            spawning = [mid for mid in leaf.mod_ids if mid in reader.tiers and data.mods[mid].generation_type in ("prefix", "suffix") and data.mods[mid].domain == dom]
            ok = [mid for mid in spawning if leaf.tier_ok is None or mid in leaf.tier_ok]
            lvl = [mid for mid in ok if data.mods[mid].required_level <= ab.item_level] or ok
            low = [mid for mid in spawning if leaf.tier_ok is not None and mid not in leaf.tier_ok]
            for status, ids in (("ok", lvl), ("below", low)):
                if len(ids) > 1 or (status == "below" and ids):
                    u = union_text([words(data.mods[mid]) for mid in ids])
                    if u:
                        self.map[(re.sub(r"\(\s*-?[\d.]+\s*-\s*-?[\d.]+\s*\)", "#", text), status)] = u
                        if status == "below":  # a mod of one fixed value per tier ("35% increased Movement Speed"): its below row is keyed by
                            self.map.setdefault((text, status), u)  # the wanted tier's own text, never drawn with the wanted figure

    def fill(self, r: dict) -> dict:
        below = r["tier"]["tag"] == "below"
        if r["any"] or ("#" not in r["text"] and not below):
            return r
        u = self.map.get((r["text"], "below" if below else "ok"))
        return dict(r, text=u, hashed=r["text"]) if u else r


def veiled_row(side: str) -> dict:
    text = VOCAB["game_text"]["veiled_" + side]
    return {"side": side, "text": text, "tier": {"tag": "", "roll_min": None, "essence": None}, "source": "veiled", "wanted": False, "any": False,
            "key": f"{side}|{text}||veiled"}


# --- the build ----------------------------------------------------------------------------------------------------------------------------

def build_board(plan, data, craft: str, source: str = "", generated: bool = False) -> dict:
    """The capped board of `plan` (a `Plan` as the planner's entry returns it) on `data`, named `craft`. `source` is said in the board's
    source line (the saved plan's path); `generated` marks a target the program generated, not a player's item (audit 114)."""
    ab = plan.abstraction
    chain = chain_of_plan(plan)
    m = chain.m
    goals = chain.goals
    starts = getattr(plan, "starts", None)
    start_item = plan.target.start_item if starts is None else starts.chosen.item
    start_price = float(plan.start_price.chaos)
    labels = [k[1] if k[0] == "action" else None for k in chain.keys]
    key = np.asarray(chain.key)
    used = [labels[int(k)] for k in np.unique(key) if labels[int(k)] is not None]
    forced = essence_notes(data, ab.base_id, used)
    reader = _StateReader(ab, start_item, forced, plan.target.influences)
    rows_of = Rows(data)
    rows_of.set_base(ab.base_id, ab.item_level)
    ranges = Ranges(data, ab, reader)

    # visits per craft (the page's own solve) and the expected cost to finish (the solver's values, else solved here)
    done = _solved(chain)
    visits = np.where(done.finishing, done.visits, 0.0) if done.solved else np.zeros(m)
    T = chain.kernels
    kptr, ksucc, kprob = T.k_ptr, np.asarray(T.k_succ, dtype=np.int64), np.asarray(T.k_prob, dtype=float)
    kern = np.asarray(chain.kernel, dtype=np.int64)
    cost = np.asarray(chain.cost, dtype=float)

    restart = np.array([labels[int(k)] is not None and action_kind(labels[int(k)])[0] == "buy" for k in key], dtype=bool)

    # ---- per state: the card as the player sees it (the page's rows, the offer, the imprints)
    cap = {(side, rar): _capacity(data, ab.base_id, side, rar) for side in SIDES for rar in Rarity}

    _rows_cache = {}

    _wanted_shorts = {}

    def state_rows(state) -> dict:
        if state in _rows_cache:
            return _rows_cache[state]
        _rows_cache[state] = r = _state_rows(state)
        return r

    def _state_rows(state) -> dict:
        card = card_of_states(ab, [state], reader)
        out = {}
        for side, slots in ((Side.PREFIX, card.prefixes), (Side.SUFFIX, card.suffixes)):
            rs = []
            for slot in slots:
                r = rows_of.row(slot, side.value)
                if r["any"] and re.fullmatch(r"any (?!mod)[\w ]+ mod", r["text"] or ""):
                    # main since #1725 names a tagged unwanted mod "any attack mod": the board's own tag rule below says it (H60)
                    r = dict(r, text="any mod", key=f"{side.value}|any mod||")
                if r["source"] == "fractured" and not r["wanted"] and r["text"] == FAMILY_TYPE_TEXT:
                    r = dict(r, text="any mod", any=True, key=f"{side.value}|any mod||fractured")
                if not r["any"] and not r["wanted"] and r["source"] is None:
                    # an unwanted mod the plan tells apart by its family: to the player it is an unwanted mod (it decides nothing he
                    # does; where it would, the next action differs and the item is another one)
                    r = dict(r, text="any mod", any=True, family=r["text"], tier={"tag": "", "roll_min": None, "essence": None}, key=f"{side.value}|any mod||")
                rs.append(ranges.fill(r))
            # the page puts fractured, wanted, other, crafted, then the filler: keep "any mod" before "empty"
            rs.sort(key=lambda x: (x["text"] == "empty", x["any"] and x["text"] != "empty", x["source"] in ("crafted", "metamod")))
            out[side.value] = rs
        # an unwanted mod's attack or caster tag (a player reads it off the mod text; a metamod or a bench lock decides by it): the unwanted
        # rows of each side carry as many tags as the item's unwanted mods of that side hold (H60, #1623); where it decides nothing the
        # items merge again (their tables agree) and the card drops it (item_json)
        for side in (Side.PREFIX, Side.SUFFIX):
            tg = []
            for slot in state.slots:
                if slot.side is side and not slot.crafted and not any(getattr(c, "name", str(c)) != "ABSENT" for c in slot.contribution):
                    t = kind_tags(slot.kind)
                    tg.append("attack" if "attack" in t else "caster" if "caster" in t else None)
            tg = sorted((t for t in tg if t), reverse=True)
            for i, r in enumerate(out[side.value]):
                if tg and r["any"] and r["text"] == "any mod" and r["source"] is None:
                    t = tg.pop(0)
                    out[side.value][i] = dict(r, tag=t, key=r["key"] + "|tag=" + t)
        # the veiled placeholder: a slot whose kind is a veiled family ("VeiledPrefix", at most one per item); the page may draw it
        # "any mod" or already as the veiled row: as many veiled rows per side as such slots, never more (helmet/R24 trace 2026-11-30:
        # the board drew two veiled rows for one placeholder)
        for side_ in ("prefix", "suffix"):
            n_ = sum(1 for slot in state.slots if not slot.crafted and slot.side.value == side_ and slot.kind.split("@")[0] in ("VeiledPrefix", "VeiledSuffix"))
            have_ = sum(1 for r in out[side_] if r["source"] == "veiled")
            for i, r in enumerate(out[side_]):
                if have_ >= n_:
                    break
                if r["text"] == "any mod" and r["source"] is None:
                    out[side_][i] = veiled_row(side_)
                    have_ += 1
            if have_ > n_:  # rows the page drew veiled beyond the placeholders: mods unveiled and picked ("^Family"), drawn below
                for i, r in enumerate(out[side_]):
                    if have_ <= n_:
                        break
                    if r["source"] == "veiled":
                        out[side_][i] = {"side": side_, "text": "any mod", "tier": {"tag": "", "roll_min": None, "essence": None}, "source": None, "wanted": False, "any": True, "key": f"{side_}|any mod||"}
                        have_ -= 1
        # a mod unveiled and picked ("^<family>"): drawn as that mod, marked "(из вуали)" (coordinator 2026-11-30), unless the page already
        # draws it as a wanted row
        for slot in state.slots:
            if slot.crafted or not slot.kind.startswith("^"):
                continue
            fam_ = slot.kind[1:].split("@")[0]
            side_ = slot.side.value
            fam_mods = [m for m in data.mods.values() if m.domain == "unveiled" and fam_ in (m.families or ())]
            if not fam_mods:
                continue
            # the mods of one unveiled family differ (Life / Mana, Life / Regenerate Mana): the row names what they share, "… " for the rest
            texts_ = sorted({mod_text(m) for m in fam_mods})
            parts0 = texts_[0].split(" / ")
            common = [p_ for p_ in parts0 if all(p_ in t_.split(" / ") for t_ in texts_)]
            txt_ = texts_[0] if len(texts_) == 1 else (" / ".join(common) + " / …" if common else short_text(texts_[0]))
            if "w" not in _wanted_shorts:
                tc_ = card_of_target(data, plan.target, start_item, forced)
                _wanted_shorts["w"] = {short_text(sl.text) for sl in list(tc_.prefixes) + list(tc_.suffixes) if getattr(sl, "tone", "") == "wanted"}
            if len(texts_) > 1 and _wanted_shorts["w"] & {short_text(x_) for x_ in texts_}:
                txt_ += " " + VOCAB["any_row"]["other_version"]  # the wanted version is drawn in full: this one is another of the family
            shorts_ = {short_text(t_) for t_ in texts_}
            if any(r["text"] in texts_ or r["text"] == txt_ or (not r["any"] and short_text(r["text"]) in shorts_) for r in out[side_]):
                continue  # the page already draws the unveiled mod (as a wanted row): not twice
            for i, r in enumerate(out[side_]):
                if r["text"] == "any mod" and r["source"] is None:
                    out[side_][i] = {"side": side_, "text": txt_, "tier": {"tag": "", "roll_min": None, "essence": None}, "source": "unveiled", "wanted": False, "any": False, "key": f"{side_}|{txt_}||unveiled"}
                    break
        out["offer"] = [offer_row(data, reader, entry) for entry in state.offer]
        out["imprints"] = len(state.imprints)
        # what each imprint holds, by the short names of its rows that decide the route (an imprint is a copy of the item it was made of)
        out["imprint_of"] = sorted(MR.imprint_key(state_rows(imp), imp.flags.rarity.value.title()) for imp in state.imprints)  # the item it restores
        out["rarity"] = state.flags.rarity.value.title()
        out["unopened"] = bool(state.flags.unopened)
        out["implicits"] = [rows_of.row(slot, "implicit") for slot in card.implicits]
        out["influences"] = sorted(i.value.title() for i in state.flags.influences)
        return out

    def signature(r: dict) -> tuple:
        return (tuple(x["key"] for x in r["prefix"]), tuple(x["key"] for x in r["suffix"]), tuple(x["key"] for x in r["offer"]), r["imprints"], tuple(r.get("imprint_of", ())), r["rarity"], r["unopened"])

    def junk_below(r: dict) -> dict:
        """O (dispatcher 2026-11-25, narrowing A(1)): a wanted mod below its tier is drawn as an unwanted mod ("рандомный") unless drawing it so
        makes the item look like one the plan treats otherwise (SHOW, found below by the cards' views)"""
        out = dict(r)
        for side in ("prefix", "suffix"):
            rs = [dict(x, text="any mod", any=True, wanted=False, family=x["text"], tier={"tag": "", "roll_min": None, "essence": None},
                       key=f"{side}|any mod||") if x.get("wanted") and not x["any"] and x["tier"]["tag"] == "below" and x["source"] is None else x
                  for x in r[side]]
            rs.sort(key=lambda x: (x["text"] == "empty", x["any"] and x["text"] != "empty", x["source"] in ("crafted", "metamod")))
            out[side] = rs
        return out

    # ---- THE merge rule (dispatcher 2026-11-28; model/merge.py): a card is (action, look); no merge by outcome tables any more
    states = list(chain.states)
    w = np.where(visits > 0, visits, 0.0)
    # variant (a), the owner's choice 2026-11-28 (default): classes differing only in random counts merge (V5); the other variant (b) is not built
    # B (dispatcher 2026-11-25): the bought start item is searched on the trade site by its base, rarity, item level and the mods the target
    # names (targets/start_buy.buy_spec_of -> trade_query.build_query: no filter on any other mod), so a bought Magic or Rare item holds
    # what the search does not name: every free slot of the bought item is "any mod or empty" (the planner's start state draws them empty
    # because no step it takes depends on them). A Normal item has no slot; an unopened listing is drawn by its own rule (finish.py).
    bought_free = (getattr(plan.target.start, "value", str(plan.target.start)) == "bought" and (starts is None or starts.chosen.key == "plain"))
    assert states[0] == plan.start, "the chain's first state is not the plan's start"
    raw = [state_rows(s) for s in states]
    # where a lock follows: the state's own action is a metamod / bench lock, or one of its next states' is (the tag stays there)
    lock_state = np.array([labels[int(k)] is not None and MR.is_lock(labels[int(k)]) for k in key], dtype=bool)
    succ_lock = np.zeros(len(ksucc), dtype=bool)
    inside = ksucc < m
    succ_lock[inside] = lock_state[ksucc[inside]]
    nk = len(kptr) - 1
    k_has = np.zeros(nk, dtype=bool)
    if nk:
        csum = np.concatenate(([0], np.cumsum(succ_lock)))
        k_has = (csum[np.asarray(kptr[1:], dtype=np.int64)] - csum[np.asarray(kptr[:-1], dtype=np.int64)]) > 0
    # ... but not where the state's own action rerolls (a reroll erases the random mods: their tags decide nothing there)
    reroll_state = np.array([labels[int(k)] is not None and action_kind(labels[int(k)])[0] in REROLL_KINDS for k in key], dtype=bool)
    keep_tag = lock_state | ((kern >= 0) & k_has[np.maximum(kern, 0)] & ~reroll_state)
    # V3: the below-tier rows the plan acts on (greedy, merge.pick_below), over the visited states of an action
    ent = defaultdict(float)
    for i in np.flatnonzero((w > 0) & ~restart):
        r = raw[int(i)]
        base = (r["rarity"], r["unopened"], tuple(x["key"] for x in r["offer"]), r["imprints"], tuple(r.get("imprint_of", ())))
        fx, bl, fl = [], [], []
        for sd in ("prefix", "suffix"):
            fx.append(tuple(MR.strip_tag(x["key"]) for x in r[sd] if MR.matters(x, set())))
            bl.append(tuple(x["key"] for x in r[sd] if MR.is_below(x)))
            fl.append(sum(1 for x in r[sd] if x["text"] != "empty"))
        ent[(int(key[i]), base, fx[0], fx[1], bl[0], bl[1], fl[0], fl[1])] += float(w[i])
    below_named, pick_log = MR.pick_below(ent, float(w[~restart].sum()))
    srows = []
    sig_id: dict[tuple, int] = {}
    sig_of = np.zeros(m, dtype=np.int64)
    for i, s in enumerate(states):
        r = MR.apply(raw[i], below_named, bool(keep_tag[i]))
        if i == 0 and bought_free and not r["unopened"] and r["rarity"] != "Normal":
            r = dict(r, bought_free=True, **{side: [dict(x, text="any mod or empty", key=f"{side}|any mod or empty||") if x["text"] == "empty" else x for x in r[side]]
                                              for side in ("prefix", "suffix")})
        sg = signature(r)
        if sg not in sig_id:
            sig_id[sg] = len(sig_id)
            srows.append(r)
        sig_of[i] = sig_id[sg]
    goal_rows = [state_rows(g) for g in goals]
    BUY = 0
    block = np.zeros(m, dtype=np.int64)
    first: dict[tuple, int] = {}
    for i in range(m):
        if restart[i]:
            block[i] = BUY
            continue
        k = (int(key[i]), int(sig_of[i]))
        if k not in first:
            first[k] = len(first) + 1
        block[i] = first[k]
    nblocks = len(first) + 1
    act_of_block = {BUY: None}
    for (k, sg), b in first.items():
        act_of_block[b] = k
    act_of_block = {b: a for b, a in act_of_block.items() if a is not None}

    def tables(block, nblocks):
        """per block: {dest: chance} mixed over its states by visits (a state of no visits counts 1 when its block has none), dest = block
        number or -1 for the goal: the card's chances are the visit-weighted means of its members' tables."""
        GOAL = -1
        ktab = {}
        for k in np.unique(kern[kern >= 0]):
            a, b = int(kptr[k]), int(kptr[k + 1])
            t = defaultdict(float)
            for d, p in zip(ksucc[a:b].tolist(), kprob[a:b].tolist()):
                t[GOAL if d >= m else int(block[d])] += p
            ktab[int(k)] = t
        tot = np.bincount(block, weights=w, minlength=nblocks)
        cnt = np.bincount(block, minlength=nblocks)
        btab = [defaultdict(float) for _ in range(nblocks)]
        for i in range(m):
            k = int(kern[i])
            if k < 0:
                continue
            bi = int(block[i])
            wt = w[i] / tot[bi] if tot[bi] > 0 else 1.0 / cnt[bi]
            for d, p in ktab[k].items():
                btab[bi][d] += wt * p
        return ktab, btab

    def l1(a, b):
        return sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in set(a) | set(b))

    def finish_values(block, nblocks):
        """the cost to finish from each block on the blocks' own chain (the buy as the purchase and the restarts)"""
        _, bt = tables(block, nblocks)
        iv = np.bincount(block, weights=w, minlength=nblocks)
        iv[BUY] += 1.0
        bt_ = defaultdict(float)
        bt_[int(block[0])] += 1.0 / iv[BUY]
        for i in np.flatnonzero(block == BUY):
            for d, p in ktab0[int(kern[i])].items():
                bt_[d] += p * w[i] / iv[BUY]
        bt[BUY] = bt_
        pr = np.zeros(nblocks)
        for b in range(nblocks):
            sel = block == b
            pr[b] = start_price if b == BUY else (float(np.average(cost[sel], weights=w[sel])) if w[sel].sum() > 0 else float(np.mean(cost[sel])))
        return bt, block_to_finish(bt, pr, nblocks), iv

    merged_counts = 0
    # V5: blocks of one action and one look without its random counts merge when their tables over the (merged) blocks agree within
    # P_TOL per destination (a self-loop read as a loop on the merged block) and their costs to finish within V_TOL; until none merges
    ktab0, _ = tables(block, nblocks)
    bt, vb, iv = finish_values(block, nblocks)
    firsti = {}
    for i in range(m):
        firsti.setdefault(int(block[i]), i)
    grp = defaultdict(list)
    for b in range(1, nblocks):
        r = srows[int(sig_of[firsti[b]])]
        grp[(act_of_block.get(b),) + signature({**r, "prefix": [x for x in r["prefix"] if not x["any"] or x["source"] == "fractured"],
                                                 "suffix": [x for x in r["suffix"] if not x["any"] or x["source"] == "fractured"]})].append(b)
    # a merged card draws per side the range of its members' random counts ("… или пусто"): no other class with the same named rows
    # (whatever its action) may hold a count inside that box, else one item would fit two cards (I32); such a merge is refused
    cnt_of, byl = {}, defaultdict(list)
    for lk, bs in grp.items():
        for b in bs:
            r = srows[int(sig_of[firsti[b]])]
            # per side the (least, most) random mods: a bought item's free slot ("any mod or empty") spans a range of its own
            cnt_of[b] = tuple((sum(1 for x in r[sd] if x["any"] and x["source"] != "fractured" and x["text"] == "any mod"),
                               sum(1 for x in r[sd] if x["any"] and x["source"] != "fractured" and x["text"] in ("any mod", "any mod or empty")))
                              for sd in ("prefix", "suffix"))
            byl[lk[1:]].append(b)
    look_of = {b: lk[1:] for lk, bs in grp.items() for b in bs}
    mem = {b: {b} for b in range(nblocks)}

    def box_ok(b, h):
        us = mem[find(b)] | mem[find(h)]
        lo = [min(cnt_of[x][k][0] for x in us) for k in (0, 1)]
        hi = [max(cnt_of[x][k][1] for x in us) for k in (0, 1)]
        # the bought item's own class (its free slots are a range: the purchase card) never blocks a merge of the others
        return not any(o not in us and o != int(block[0]) and all(cnt_of[o][k][0] <= hi[k] and lo[k] <= cnt_of[o][k][1] for k in (0, 1)) for o in byl[look_of[b]])
    rep = list(range(nblocks))

    def find(x):
        while rep[x] != x:
            rep[x] = rep[rep[x]]
            x = rep[x]
        return x
    for _ in range(20):
        changed = False
        for bs in grp.values():
            if len(bs) < 2:
                continue
            heads = []
            for b in sorted(bs, key=lambda b: -iv[b]):
                tb = defaultdict(float)
                for d, p in bt[b].items():
                    tb[find(d) if d >= 0 else d] += p
                for h, th, vh in heads:
                    if find(h) == find(b):
                        break
                    mk = lambda d: -9 if d in (find(b), find(h)) else d
                    a_, c_ = defaultdict(float), defaultdict(float)
                    for d, p in tb.items():
                        a_[mk(d)] += p
                    for d, p in th.items():
                        c_[mk(d)] += p
                    if max(abs(a_.get(d, 0.0) - c_.get(d, 0.0)) for d in set(a_) | set(c_)) <= MR.P_TOL and abs(vb[b] - vh) <= MR.V_TOL * max(vh, 1e-9) \
                            and box_ok(b, h):
                        rb_, rh_ = find(b), find(h)
                        mem[rh_] = mem[rh_] | mem[rb_]
                        rep[rb_] = rh_
                        changed = True
                        merged_counts += 1
                        break
                else:
                    heads.append((b, tb, vb[b]))
        if not changed:
            break
    newid, root_id = {}, {}
    for b in range(nblocks):
        t = find(b)
        if t not in root_id:
            root_id[t] = len(root_id)
        newid[b] = root_id[t]
    block = np.array([newid[int(b)] for b in block], dtype=np.int64)
    act_of_block = {newid[b]: a for b, a in act_of_block.items()}
    nblocks = len(set(newid.values()))
    # the rule's report (check M2/M3): same look (the card's rows by the rule), other action, by visits
    _by = defaultdict(lambda: defaultdict(float))
    for i in np.flatnonzero((w > 0) & ~restart):
        _by[int(sig_of[i])][labels[int(key[i])] or "?"] += float(w[i])
    _tot = float(w[~restart].sum())
    _cases = []
    for sg_, acts_ in _by.items():
        if len(acts_) > 1:
            srt = sorted(acts_.items(), key=lambda kv: -kv[1])
            _cases.append({"minor_share": sum(v for _, v in srt[1:]) / _tot, "actions": [[a, v / _tot] for a, v in srt],
                           "look": [MR.strip_tag(x["key"]) for sd in ("prefix", "suffix") for x in srows[sg_][sd] if x["text"] != "empty"]})
    _cases.sort(key=lambda c: -c["minor_share"])
    merge_report = {"rule": "V3", "count_merge": True, "merged_by_counts": merged_counts, "below_named": sorted(below_named),
                    "below_pick": [[k, v] for k, v in pick_log], "tag_states": int(keep_tag.sum()), "same_look_other_action": sum(c["minor_share"] for c in _cases),
                    "same_look_bound": MR.SAME_LOOK_BOUND, "same_look_cases": _cases[:8], "chance_basis": "visit-weighted mean"}
    ktab, btab = tables(block, nblocks)
    item_visits = np.bincount(block, weights=w, minlength=nblocks)
    item_visits[BUY] += 1.0  # the first purchase
    # hidden spread: how far one state's table is from its item's
    spread = np.zeros(nblocks)
    for i in range(m):
        k = int(kern[i])
        if k >= 0 and w[i] > 0:
            spread[block[i]] = max(spread[block[i]], l1(ktab[k], btab[block[i]]))
    # the buy block: the first purchase lands on the start state; each rebuy as its kernel says (mixed by visits)
    buy_tab = defaultdict(float)
    buy_tab[int(block[0])] += 1.0 / item_visits[BUY]
    for i in np.flatnonzero(block == BUY):
        for d, p in ktab[int(kern[i])].items():
            buy_tab[d] += p * w[i] / item_visits[BUY]
    btab[BUY] = buy_tab
    price = np.zeros(nblocks)
    for b in range(nblocks):
        sel = block == b
        if b == BUY:
            price[b] = start_price
        else:
            ws = w[sel]
            price[b] = float(np.average(cost[sel], weights=ws)) if ws.sum() > 0 else float(np.mean(cost[sel]))
    vals = block_to_finish(btab, price, nblocks)  # the expected cost to finish from each item, on the items' own chain (the plan's numbers)
    # cost actually spent in the buy block: the first purchase plus each restart state's own cost
    buy_cost = start_price + float((w[block == BUY] * cost[block == BUY]).sum())

    def block_kind(b):
        a_ = act_of_block.get(b)
        return action_kind(labels[a_])[0] if a_ is not None and labels[a_] else ("buy" if b == BUY else "none")

    # ---- which items are drawn: often held (DRAW_VISITS), then closed so every drawn item reaches the goal by drawn outcomes
    arrivals = np.zeros(nblocks)
    arrivals[int(block[0])] += 1.0
    for b_ in range(nblocks):
        for d, p in btab[b_].items():
            if d >= 0 and d != b_:
                arrivals[d] += item_visits[b_] * p
    ranked = sorted(range(nblocks), key=lambda b_: (-arrivals[b_], b_))
    flow = lambda b, d: item_visits[b] * btab[b].get(d, 0.0)

    def best_next(b):
        """the way on from b toward the goal: the goal itself when an outcome reaches it, else the heaviest outcome that brings the item closer
        to done (its cost to finish drops), else the outcome closest to done"""
        if -1 in btab[b]:
            return -1
        outs = sorted(((vals[d] >= vals[b], -flow(b, d) if vals[d] < vals[b] else vals[d], d) for d in btab[b] if d != b))
        return outs[0][2] if outs else None

    # net flow of an edge: how much more a craft goes b -> d than d -> b (a reroll's "out and straight back" cancels; what is left is the
    # progress that successful crafts carry); the main way on from an item is its outcome with the largest net flow (NOTES 7)
    def net(b, d):
        if d == -1:
            return flow(b, -1)
        return flow(b, d) - flow(d, b)

    # reach[d]: the chance that a craft holding d gets to the goal before it gives the item up (a rebuy); the main way follows the net flow
    # that goes on to the goal, so a way most crafts leave by a rebuy is not the main one
    import scipy.sparse as _sp
    import scipy.sparse.linalg as _spl
    _r, _c, _v = [], [], []
    _g = np.zeros(nblocks)
    for b_ in range(nblocks):
        if b_ == BUY:
            continue
        for d, p in btab[b_].items():
            if d == -1:
                _g[b_] += p
            elif d != BUY:
                _r.append(b_); _c.append(d); _v.append(p)
    _A = _sp.identity(nblocks, format="csr") - _sp.csr_matrix((_v, (_r, _c)), shape=(nblocks, nblocks))
    with np.errstate(all="ignore"):
        try:
            reach = np.atleast_1d(_spl.spsolve(_A.tocsc(), _g))
        except Exception:
            reach = np.full(nblocks, np.nan)
    if not np.all(np.isfinite(reach)) or reach.min() < -1e-6 or reach.max() > 1 + 1e-6:
        # a singular system (an item the plan never leaves but by itself): the same chances by iteration, which always converges here
        _T = _sp.csr_matrix((_v, (_r, _c)), shape=(nblocks, nblocks))
        reach = np.zeros(nblocks)
        for _ in range(20000):
            nr = _T @ reach + _g
            if np.abs(nr - reach).max() < 1e-12:
                reach = nr
                break
            reach = nr
    reach = np.clip(reach, 0.0, 1.0)
    reach[BUY] = 0.0

    def main_next(b, avoid):
        outs = [(net(b, d) * (1.0 if d == -1 else reach[d]), d) for d in btab[b] if d != b and d not in avoid and d != BUY]
        outs = [x for x in outs if x[0] > 1e-12]
        if outs:
            return max(outs)[1]
        return best_next(b)

    def path_from(b, drawn, avoid=()):
        """b and the items after it on its main way on, until a drawn item or the goal"""
        path = []
        while b is not None and b != -1 and b not in drawn and b not in path:
            path.append(b)
            b = main_next(b, set(path) | set(avoid))
            if b in path:  # a loop of main ways: leave it by the way toward the goal
                b = best_next(path[-1])
        return path

    def main_way(b0):
        """The main way from b0 to the goal: the path whose steps carry the largest shares of their item's progress (net flow on to the
        goal), i.e. the shortest path under -log(share); it always ends at the goal and never visits an item twice."""
        import heapq
        share = {}
        for b_ in range(nblocks):
            ws = {d: net(b_, d) * (1.0 if d == -1 else reach[d]) for d in btab[b_] if d != b_ and d != BUY}
            ws = {d: x for d, x in ws.items() if x > 1e-15}
            tot = sum(ws.values())
            share[b_] = {d: x / tot for d, x in ws.items()} if tot > 0 else {}
        dist, prev, heap = {b0: 0.0}, {}, [(0.0, b0)]
        while heap:
            dd, b_ = heapq.heappop(heap)
            if b_ == -1:
                break
            if dd > dist.get(b_, math.inf):
                continue
            for d, x in share[b_].items():
                nd = dd - math.log(x)
                if nd < dist.get(d, math.inf) - 1e-12:
                    dist[d], prev[d] = nd, b_
                    heapq.heappush(heap, (nd, d))
        if -1 not in prev:
            return path_from(b0, set())
        out, x = [], prev[-1]
        while x != b0:
            out.append(x)
            x = prev[x]
        return [b0] + out[::-1]

    mem0 = defaultdict(list)
    for i in range(m):
        mem0[int(block[i])].append(i)
    _shape = {}

    def shape(b):
        """an item's rows with their texts left out (side, wanted, tier tag, source, any): look-alike outcomes have equal shapes"""
        if b not in _shape:
            sg = Counter(int(sig_of[i]) for i in mem0[b]).most_common(1)[0][0]
            _shape[b] = tuple(sorted((x["side"], bool(x.get("wanted")), x["tier"]["tag"] if x.get("tier") else "", x.get("source") or "", bool(x["any"]))
                                     for sd in ("prefix", "suffix") for x in srows[sg][sd]))
        return _shape[b]

    start0 = int(block[0])
    spine_blocks = main_way(start0)
    _tot_vis = float(item_visits.sum())
    _tot_cost = float(sum(item_visits[b_] * price[b_] for b_ in range(nblocks)))

    _views = {}

    def views_of(b_):
        """the distinct items (as a player sees them: rarity, unopened, offer, imprints, every row's key without the tag) behind block b_"""
        if b_ not in _views:
            _views[b_] = {(r["rarity"], r["unopened"], tuple(x["key"] for x in r["offer"]), r["imprints"], tuple(r.get("imprint_of", ())),
                           tuple(sorted(x["key"] for x in r["prefix"] if x["text"] != "empty")),
                           tuple(sorted(x["key"] for x in r["suffix"] if x["text"] != "empty")))
                          for r in (srows[sg] for sg in {int(sig_of[i]) for i in mem0[b_]})}
        return _views[b_]

    def above_fold(d):
        """K: an item a craft holds often enough, or spends enough on, to be no rare outcome (FOLD_SHARE of the plan's actions or cost)"""
        return d != BUY and (item_visits[d] >= FOLD_SHARE * _tot_vis or item_visits[d] * price[d] >= FOLD_SHARE * _tot_cost)
    def select(spine_cap):
        drawn = {BUY} | set(spine_blocks)
        # coverage: every drawn step shows its likeliest outcomes until COVER of its uses are on cards (or "again" or the goal); spine steps
        # first, then the others by how often a craft holds them; each new card brings its main way on to a drawn card or the goal
        for cover in (COVER, COVER_FULL):  # first every drawn step to COVER, then, budget left, to COVER_FULL
            done_cov = set()
            while True:
                todo = [b_ for b_ in drawn if b_ not in done_cov and b_ != BUY]
                if not todo:
                    break
                b = min(todo, key=lambda x: (x not in spine_blocks, spine_blocks.index(x) if x in spine_blocks else 0, -item_visits[x], x))
                done_cov.add(b)
                # the spine's own steps may use up to MAX_SPINE_ITEMS cards at the first pass: the main way is never folded for lack of room
                budget = spine_cap if (b in spine_blocks and cover == COVER) else min(MAX_ITEMS, spine_cap)
                if len(drawn) >= budget:
                    continue
                shown = sum(p for d, p in btab[b].items() if d == b or d == -1 or d in drawn)
                nrows = sum(1 for d in btab[b] if d != b and (d == -1 or d in drawn))
                for d, p in sorted(btab[b].items(), key=lambda dp: -dp[1]):
                    if nrows >= ROWS_PER_STEP:
                        break  # a step lists at most this many outcomes (finish.K_ROWS): a card no row of it could name is not drawn for it
                    forward = vals[d] < vals[b] and (p >= FWD_MIN or item_visits[b] * p >= FWD_FLOW) if d >= 0 else False  # a step toward done is never folded for coverage alone
                    if shown >= cover and not forward:
                        continue
                    if d == b or d == -1 or d in drawn:
                        continue
                    # look-alike outcomes of this step (as likely within LOOK_P, the same shape: rows that differ only by the mod's text, e.g.
                    # Fire / Cold / Lightning T2) are drawn together or not at all, so the board never treats twins differently
                    twins = [d2 for d2, p2 in btab[b].items() if d2 >= 0 and d2 != d and d2 != b and d2 not in drawn and abs(p2 - p) <= LOOK_P * p
                             and block_kind(d2) == block_kind(d) and shape(d2) == shape(d)]
                    add = set(path_from(d, drawn))
                    for d2 in twins:
                        add |= set(path_from(d2, drawn | add))
                    if len(drawn) + len(add) > budget:
                        continue
                    drawn.update(add)
                    shown += p + sum(btab[b][d2] for d2 in twins)
                    nrows += 1 + len(twins)
        # the card budget yields to one rule (agent 7, NOTES 10; agent 8 dropped the look-alike drawing, which took R13 to 103 cards): a row of a
        # drawn step that a use takes BIG_ROW or more of the time lands on a drawn card (a player meets it every few uses: he must see where it
        # goes). Look-alike outcomes left folded are said as one row with their drawn twin (finish._group_twins), which costs no card.
        # Hard limit (dispatcher, 2026-11-25): at most CARD_CAP cards; when the BIG_ROW rule alone needs more, the craft keeps the board without
        # it and stats.big_row_needs reports how many cards it would take (a plan-side finding, H61), never a board over the limit.
        def closure(drawn0, big, fold_line=False):
            dr = set(drawn0)
            for _round in range(100):  # the rule and the way to the goal, until no card is added
                n_before = len(dr)
                for _ in range(100):
                    add = set()
                    for b_ in sorted(dr - {BUY}):
                        for d, p in btab[b_].items():
                            if d < 0 or d == b_ or d in dr or d in add:
                                continue
                            if big and p >= BIG_ROW - 1e-9:
                                add |= set(path_from(d, dr | add))
                            elif fold_line and (p >= FOLD_ROW - 1e-9 or above_fold(d)):
                                # K never draws an item a player cannot tell from a drawn one (I32): where the plan acts otherwise on
                                # an item that looks the same, that is a hidden choice of the plan, said on the folded row, not a card
                                pa = path_from(d, dr | add)
                                if not any(views_of(x) & views_of(y) for x in pa for y in (dr | add | set(pa)) - {BUY} if x != y):
                                    add |= set(pa)
                    if not add:
                        break
                    dr |= add
                for _ in range(100):  # a drawn item that cannot reach the goal through drawn items gets its way toward done (best_next) drawn too
                    good = reaches_goal(dr, btab)
                    bad = [b_ for b_ in dr if b_ not in good and b_ != BUY]
                    if not bad:
                        break
                    for b_ in bad:
                        x, seen_ = best_next(b_), set()
                        while x is not None and x != -1 and x not in good and x not in seen_:
                            seen_.add(x)
                            dr.add(x)
                            x = best_next(x)
                if len(dr) == n_before:
                    break
            return dr
        # K (dispatcher 2026-11-25): folding is for rare outcomes only. Above the fold line an item gets its card whatever makes it distinct:
        # a row of a drawn step with FOLD_ROW of its uses (the I8 line), or an item holding FOLD_SHARE of the plan's actions or cost. The
        # card cap still wins: where the line needs more cards, the board keeps BIG_ROW alone and stats.fold_line_needs says how many.
        big_row_needs = None
        fold_line_needs = None
        full = closure(drawn, True, True)
        if len(full) - 1 > CARD_CAP:
            fold_line_needs = len(full) - 1
            full = closure(drawn, True)
        if len(full) - 1 > CARD_CAP:
            big_row_needs = len(full) - 1
            full = closure(drawn, False)
        cap_k = CARD_CAP - len(tuple(getattr(plan, "finish_steps", ()) or ()))  # each finish step gets a card of its own after this
        if fold_line_needs is not None and len(full) - 1 <= cap_k:
            # K under the cap (merge rule, 2026-11-28: a card is a situation of the plan, the most visited first): where the whole fold line
            # does not fit, the items above it that a drawn step leads to are drawn heaviest first (visits per craft), each with its way
            # to the goal, while the cap holds; the rest stay folded (R13: a class of 58% of the visits had been left folded)
            while True:
                cand = sorted({d for b_ in full - {BUY} for d in btab[b_] if d >= 0 and d not in full and above_fold(d)}, key=lambda d: (-item_visits[d], d))
                added = False
                for d in cand:
                    pa = path_from(d, full)
                    if any(views_of(x) & views_of(y) for x in pa for y in (full | set(pa)) - {BUY} if x != y):
                        continue
                    new = closure(full | set(pa), big_row_needs is None)  # an added card's 20% rows come with it (BIG_ROW)
                    if len(new) - 1 <= cap_k:
                        full = new
                        added = True
                        break
                if not added:
                    break
        return full, (big_row_needs, fold_line_needs)
    # the hard card limit holds on every craft: when the coverage and the way to the goal overflow CARD_CAP, the coverage budget shrinks
    for spine_cap in range(MAX_SPINE_ITEMS, 4, -3):
        drawn, (big_row_needs, fold_line_needs) = select(spine_cap)
        if len(drawn) - 1 <= CARD_CAP:
            break
    # 2026-11-30 (readers: a folded row with no card is a place to stop): when the plan's items fit under the card cap, every item gets its
    # card; an item that looks the same as another card (I32, a hidden choice of the plan) stays folded, the more visited of the two drawn
    _cap_all = CARD_CAP - len(tuple(getattr(plan, "finish_steps", ()) or ()))
    _added_all = set()
    if nblocks - 1 <= _cap_all:
        for b_ in sorted(range(nblocks), key=lambda x: -item_visits[x]):
            if b_ in drawn or b_ == BUY:
                continue
            if not any(views_of(b_) & views_of(y) for y in drawn - {BUY}):
                drawn.add(b_)
                _added_all.add(b_)
        # an item drawn by this rule whose likely outcome (FOLD_ROW) still has no card (a look-alike the plan treats otherwise) adds a
        # place to stop instead of removing one: it stays folded, as before the rule (w0025-belt: 41-97% rows folded on such cards)
        for _ in range(100):
            bad_ = {b_ for b_ in _added_all if b_ in drawn and (any(d >= 0 and d != b_ and d not in drawn and p_ >= FOLD_ROW for d, p_ in btab[b_].items())
                    or not any(x != b_ and btab[x].get(b_, 0.0) > 0 for x in drawn))}  # ... or no drawn row leads to it (R1)
            if not bad_:
                break
            drawn -= bad_
    folded = [b for b in range(nblocks) if b not in drawn]

    # ---- folded costs: what a craft spends in folded items after an outcome of each drawn step, until it is back on a drawn item or done
    hf = folded_cost(folded, btab, price)
    fsteps = folded_cost(folded, btab, [1.0] * nblocks)  # actions a craft takes in folded items before it is back on the board
    # ... and of which actions (by game name), so that a folded row names the actions it hides with their counts and cost (agent 8, C7)
    def _act_name(b_):
        a_ = act_of_block.get(b_)
        return craft_name(labels[a_]) if a_ is not None and labels[a_] else ""
    _an = {b_: _act_name(b_) for b_ in folded}
    _names = sorted(set(_an.values()) - {""})
    fsteps_by = {nm: folded_cost(folded, btab, [1.0 if _an.get(b_) == nm else 0.0 for b_ in range(nblocks)]) for nm in _names} if len(_names) <= 40 else {}
    fexit = folded_exit(folded, btab)  # where a craft comes back on the board from each folded item: {drawn block or -1 (goal): chance}
    # ---- the items' cards
    rep_rows = {}
    members = defaultdict(list)
    for i in range(m):
        members[int(block[i])].append(i)
    for b in drawn:
        if b == BUY:
            continue
        sigs = Counter(int(sig_of[i]) for i in members[b])
        if len(sigs) == 1:
            rep_rows[b] = (srows[next(iter(sigs))], "item")
        else:
            rep_rows[b] = (merged_rows([srows[s] for s in sigs], cap, ab), "reroll" if block_kind(b) in REROLL_KINDS else "item")
    start_b = int(block[0])
    rep_rows[BUY] = (rep_rows[start_b][0], "buy")

    target = card_of_target(data, plan.target, start_item, forced)
    # a "k of n" requirement of the target: its members are no slot of a side; the card draws them under the item as a group
    target_groups = []
    for g in getattr(target, "groups", ()) or ():
        mk = re.match(r"at least (\d+) of (\d+)", g.heading)
        rows = []
        for sl in g.members:
            side = next((x for x in sl.marks if x in ("prefix", "suffix")), "suffix")
            rows.append(ranges.fill(rows_of.row(sl, side)))
        target_groups.append({"at_least": int(mk.group(1)) if mk else 1, "of": int(mk.group(2)) if mk else len(rows), "rows": rows})
    target_rows = {"prefix": [ranges.fill(rows_of.row(s, "prefix")) for s in target.prefixes], "suffix": [ranges.fill(rows_of.row(s, "suffix")) for s in target.suffixes],
                   "implicits": [rows_of.row(s, "implicit") for s in target.implicits], "offer": [], "imprints": 0, "rarity": "Rare"}

    # ---- steps and outcomes over drawn items
    def rows_flat(r):
        return [x for x in r["prefix"] + r["suffix"] if not x["any"] or x["source"] == "fractured"]

    def counts(r, side):
        return sum(1 for x in r[side] if x["text"] == "any mod"), sum(1 for x in r[side] if x["text"] == "any mod or empty")

    _vk_of, _fam_state = {}, {}  # S reveal: view per signature, unwanted families per state (shared by every step)
    steps = {}
    for b in drawn:
        act = act_of_block.get(b)
        if b == BUY:
            kind, game = "buy", VOCAB["action_kinds_buy_name"]
            label = "buy"
        elif act is None or labels[act] is None:
            continue
        else:
            label = labels[act]
            kind, game = action_kind(label)
        outs = defaultdict(float)
        fold = 0.0
        fold_cost = 0.0
        goal_split = defaultdict(float)
        for d, p in btab[b].items():
            if d == -1:
                outs["goal"] += p
            elif d in drawn:
                outs[d] += p
            else:
                fold += p
                fold_cost += item_visits[b] * p * hf[d]
        if b == BUY:
            cpc = buy_cost
        else:
            cpc = item_visits[b] * price[b]
        game = beast_words(label, game)
        steps[b] = {"kind": kind, "game": game, "label": label, "outs": outs, "fold": fold, "fold_cost": fold_cost, "cpc": cpc}
    # goal outcomes: what the goal states hold, per step (the change is computed against the heaviest goal state of each step)
    goal_rep = {}
    # the goal entries of each kernel, found once (vectorised): most kernels have none, so a state's own loop is a dict lookup
    _ge = np.flatnonzero(np.asarray(ksucc) >= m)
    _kof = np.searchsorted(np.asarray(kptr), _ge, side="right") - 1
    goal_by_k = defaultdict(list)
    for k_, d_, p_ in zip(_kof.tolist(), (np.asarray(ksucc)[_ge] - m).tolist(), np.asarray(kprob)[_ge].tolist()):
        goal_by_k[k_].append((d_, p_))
    for b in steps:
        best = defaultdict(float)
        for i in members.get(b, []):
            gk = goal_by_k.get(int(kern[i]))
            if not gk:
                continue
            for d, p in gk:
                best[d] += p * max(w[i], 1e-12)
        if best:
            goal_rep[b] = max(best.items(), key=lambda kv: kv[1])[0]

    # ---- numbering (D1): the spine first, then the branches depth first; stable for one plan (ties by item number of the first state)
    order_key = {b: (min(members[b]) if members.get(b) else -1) for b in drawn}

    def ranked_outs(b):
        st = steps.get(b)
        if not st:
            return []
        return sorted(((p, d) for d, p in st["outs"].items()), key=lambda pd: (-pd[0], order_key.get(pd[1], -2) if pd[1] != "goal" else -3))

    spine = [BUY] + spine_blocks  # the main way from the start to the goal (net flow, see above)
    number = {}
    parent = {}
    for b in spine:
        number[b] = len(number) + 1
    for i, b in enumerate(spine[1:], 1):
        parent[b] = spine[i - 1]

    def dfs(b):
        for p, d in ranked_outs(b):
            if d == "goal" or d in number:
                continue
            number[d] = len(number) + 1
            parent[d] = b
            dfs(d)

    sys.setrecursionlimit(100000)
    for b in spine:
        dfs(b)
    for b in sorted(drawn, key=lambda b: order_key[b]):  # drawn but not reached by drawn outcomes from the buy (should not happen)
        if b not in number:
            number[b] = len(number) + 1
    iid = {b: f"i{number[b]}" for b in number}

    # ---- items JSON
    # a mod a drawn step's own title names (an essence's forced mod, not wanted): each card that step lands on draws it by its name on one
    # unwanted row of its side (agent 7, NOTES 10). The states do not keep an erased junk mod's family, so the words come from the flows:
    # "X (не нужен)" when every arrival on the card is that step's landing, "X (не нужен) или лишний ..." when other ways in bring another
    # unwanted mod there
    flow_in = defaultdict(float)
    for src_, row_ in enumerate(btab):
        for d_, p_ in row_.items():
            if d_ >= 0:
                flow_in[d_] += float(item_visits[src_]) * p_
    named_on = defaultdict(list)
    for b_, st_ in steps.items():
        if st_["kind"] != "essence" or b_ not in drawn:
            continue
        fr_ = essence_row(data, reader, st_["game"], ab.base_id)
        tgt = {short_text(x["text"]) for sd in ("prefix", "suffix") for x in target_rows[sd] if not x["any"]}
        if fr_ is None or short_text(fr_["text"]) in tgt:
            continue  # a target mod is drawn as the target's row where every item holds it
        for d_, p_ in btab[b_].items():
            if d_ >= 0 and d_ != BUY and d_ in drawn and flow_in[d_] > 0:
                named_on[d_].append((fr_, float(item_visits[b_]) * p_ / flow_in[d_]))

    # (dispatcher 2026-11-28) a forced essence mod the target does not want is named on a card where every item of the card holds it (read
    # off the items themselves, whatever way they came in: a merged card's flows never reach the old 99.9% share)
    _ess_rows = []
    for lb in used:
        if action_kind(lb)[0] == "essence":
            fr_ = essence_row(data, reader, action_kind(lb)[1], ab.base_id)
            tgt_ = {short_text(x["text"]) for sd in ("prefix", "suffix") for x in target_rows[sd] if not x["any"]}
            if fr_ is not None and short_text(fr_["text"]) not in tgt_ and fr_ not in _ess_rows:
                _ess_rows.append(fr_)
    if _ess_rows:
        # the planner does not keep an unwanted mod's family, so which items hold the forced mod is read off the ways in: an item holds it
        # when every way into it is that essence, or an action that keeps the mods (an Exalted Orb, a bench craft, ...) from an item that
        # holds it (a fixed point over the plan's chain; the bought item and any other action do not give it)
        KEEP_KINDS = {"exalt", "regal", "augment", "bench", "remove_crafted", "divine", "blessed", "fracture", "veiled_exalt", "beast", "lock", "unveil", "pick"}
        kind_of_state = [action_kind(labels[int(k)])[0] if labels[int(k)] else "none" for k in key]
        for fr_ in _ess_rows:
            ess_states = np.array([labels[int(k)] is not None and action_kind(labels[int(k)])[0] == "essence" and short_text(essence_row(data, reader, action_kind(labels[int(k)])[1], ab.base_id)["text"] if essence_row(data, reader, action_kind(labels[int(k)])[1], ab.base_id) else "") == short_text(fr_["text"]) for k in np.unique(key)], dtype=bool)
            ess_key = {int(k): bool(v) for k, v in zip(np.unique(key), ess_states)}
            hold = np.ones(m, dtype=bool)
            hold[0] = False
            src_ok = np.array([ess_key.get(int(key[j]), False) or kind_of_state[j] in KEEP_KINDS for j in range(m)], dtype=bool)
            gives = np.array([ess_key.get(int(key[j]), False) for j in range(m)], dtype=bool)
            for _it in range(200):
                bad_ = np.zeros(m, dtype=bool)
                for j in range(m):
                    k_ = int(kern[j])
                    if k_ < 0 or w[j] <= 0:
                        continue
                    if gives[j] or (src_ok[j] and hold[j]):
                        continue
                    sc = ksucc[kptr[k_]:kptr[k_ + 1]]
                    sc = sc[sc < m]
                    bad_[sc] = True
                bad_[0] = True
                new_hold = hold & ~bad_
                if (new_hold == hold).all():
                    break
                hold = new_hold
            for b_ in drawn:
                if b_ == BUY or not members.get(b_):
                    continue
                mem_ = [i for i in members[b_] if w[i] > 0] or members[b_]
                if all(hold[i] for i in mem_) and not any(f is fr_ for f, _ in named_on.get(b_, [])):
                    named_on[b_].append((fr_, 1.0))

    def name_forced(b, r):
        for fr_, share in named_on.get(b, []):
            sd = fr_["side"]
            if any(not x["any"] and short_text(x["text"]) == short_text(fr_["text"]) for x in r[sd]):
                continue  # the card names it already
            rows = [dict(x) for x in r[sd]]
            for want in ("any mod", "any mod or empty"):
                k = next((j for j, x in enumerate(rows) if x["text"] == want and x.get("source") is None and not x.get("named")), None)
                if k is not None:
                    # named only where every item of the card holds it (rule 1: a row never stands for "X or another mod")
                    if share >= 0.999 and want == "any mod":
                        rows[k].update(named=fr_["text"], named_all=True)
                    break
            r = dict(r, **{sd: rows})
        return r

    def view_key(r):
        """one concrete item as a player sees it (the key of views_of below)"""
        return (r["rarity"], bool(r.get("unopened")), tuple(x["key"] for x in r["offer"]), r["imprints"], tuple(r.get("imprint_of", ())),
                tuple(sorted(x["key"] for x in r["prefix"] if x["text"] != "empty")),
                tuple(sorted(x["key"] for x in r["suffix"] if x["text"] != "empty")))

    def view_dict(v):
        return {"rarity": v[0], "unopened": v[1], "offer": list(v[2]), "imprints": v[3], "imprint_of": list(v[4]), "prefix": list(v[5]), "suffix": list(v[6])}

    def views_of(b):
        """every distinct item the card stands for, as a player sees it (check I26-I28): rarity, unopened, offer, imprints, and each side's
        rows by key (an unwanted mod is "any mod": the player sees a mod the route does not care about)"""
        out = set()
        for i in members.get(b, []):
            r = srows[int(sig_of[i])]
            out.add((r["rarity"], bool(r.get("unopened")), tuple(x["key"] for x in r["offer"]), r["imprints"], tuple(r.get("imprint_of", ())),
                     tuple(sorted(x["key"] for x in r["prefix"] if x["text"] != "empty")),
                     tuple(sorted(x["key"] for x in r["suffix"] if x["text"] != "empty"))))
        return [{"rarity": v[0], "unopened": v[1], "offer": list(v[2]), "imprints": v[3], "imprint_of": list(v[4]), "prefix": list(v[5]), "suffix": list(v[6])}
                for v in sorted(out)]

    # same look, other action (dispatcher 2026-11-28): two drawn cards whose items look the same by the rule but take other actions say on
    # the card what tells them apart, where a player can see it: the family of a random mod every item of one card holds and no item of
    # the other does ("рандомный суффикс — это X"); pairs nothing visible tells apart are listed (stats.merge.hidden_pairs, a planner fault)
    def fam(i):
        return frozenset((sd, x.get("family") or x["text"]) for sd in ("prefix", "suffix") for x in raw[i][sd]
                         if (x["any"] and x.get("family") and x["text"] == "any mod") or (MR.is_below(x) and x["key"] not in below_named))
    tells, hidden_pairs = {}, []
    _vs = {b_: {view_key(srows[int(sig_of[i])]) for i in members.get(b_, [])} for b_ in drawn}
    _dr = [b_ for b_ in drawn if b_ != BUY and members.get(b_)]
    for x_, b1 in enumerate(_dr):
        for b2 in _dr[x_ + 1:]:
            if act_of_block.get(b1) == act_of_block.get(b2):
                continue
            common = _vs[b1] & _vs[b2]
            if not common:
                continue
            f1 = [fam(i) for i in members[b1] if w[i] > 0 and view_key(srows[int(sig_of[i])]) in common] or [fam(i) for i in members[b1]]
            f2 = [fam(i) for i in members[b2] if w[i] > 0 and view_key(srows[int(sig_of[i])]) in common] or [fam(i) for i in members[b2]]
            t1 = frozenset.intersection(*f1) - frozenset().union(*f2)
            t2 = frozenset.intersection(*f2) - frozenset().union(*f1)
            if t1:
                tells.setdefault(b1, set()).update(t1)
            if t2:
                tells.setdefault(b2, set()).update(t2)
            if not t1 and not t2:
                share = float(sum(w[i] for i in members[b1] + members[b2] if view_key(srows[int(sig_of[i])]) in common)) / max(float(w.sum()), 1e-300)
                hidden_pairs.append({"cards": [b1, b2], "actions": [labels[act_of_block[b1]], labels[act_of_block[b2]]], "visit_share": share})
    merge_report["hidden_pairs_blocks"] = hidden_pairs

    def tell_rows(b, r):
        for sd, ft in sorted(tells.get(b, ())):
            rows = [dict(x) for x in r[sd]]
            k = next((j for j, x in enumerate(rows) if x["any"] and x["text"] in ("any mod", "any mod or empty") and x.get("source") is None and not x.get("named") and not x.get("tell")), None)
            if k is not None:
                rows[k]["tell"] = re.sub(r"\s+", " ", re.sub(r"[+-]?\(?-?#\)?%?|[+-]?#%?", "", ft)).strip() if "#" in ft else ft  # no "#%" placeholder on a card
                r = dict(r, **{sd: rows})
        return r

    def item_json(b):
        r, kind = rep_rows[b]
        r = name_forced(b, r)
        r = tell_rows(b, r)
        # a tag shown on an unwanted row only when every state of the card holds it (else it decided nothing here)
        tagsets = {tuple(sorted(x["key"] for sd in ("prefix", "suffix") for x in srows[int(sig_of[i])][sd] if x.get("tag"))) for i in members.get(b, [])}
        if len(tagsets) > 1:
            r = dict(r, **{sd: [{k: v for k, v in dict(x, key=x["key"].split("|tag=")[0]).items() if k != "tag"} for x in r[sd]] for sd in ("prefix", "suffix")})
        if b == start_b and kind == "item":
            kind = "start"
        return {
            "id": iid[b], "n": number[b], "kind": kind, "base": data.base_items[ab.base_id].name, "rarity": r["rarity"], "item_level": ab.item_level,
            "influences": r.get("influences", []), "implicits": r.get("implicits", []), "prefixes": r["prefix"], "suffixes": r["suffix"],
            "offer": r["offer"], "imprints": r["imprints"], "imprint_of": r.get("imprint_of", []), "unopened": r.get("unopened", False),
            "visits_per_craft": float(item_visits[b]), "to_finish_chaos": float(vals[b]), "rank": 0, "loop_items": 0,
            "states": len(members.get(b, [])),
            "variants": sorted({tuple(sum(1 for x in srows[int(sig_of[i])][sd] if x["text"] != "empty") for sd in ("prefix", "suffix")) for i in members.get(b, [])}),
            "hidden_spread": float(spread[b]) if b != BUY else 0.0,
            "views": views_of(b),
        }

    items = sorted((item_json(b) for b in number), key=lambda it: it["n"])
    for rank, it in enumerate(sorted(items, key=lambda it: (-it["to_finish_chaos"] if it["kind"] != "buy" else -math.inf, it["n"]))):
        it["rank"] = rank
    by_id = {it["id"]: it for it in items}

    # ---- changes
    def change(on_rows, to_rows, kind, keeps=None):
        if kind in REROLL_KINDS:
            got = [x for x in rows_flat(to_rows) if x["wanted"] and x["key"] not in {k["key"] for k in keeps or []}]
            return [{"op": "reroll", "row": None, "keeps": keeps or [], "got": got, "count": 1, "value": None}]
        return row_diff(on_rows, to_rows)

    # ---- the outcomes of each drawn step, per landing as the player sees it: (destination item, the landing's own rows). Outcomes into one
    # item that did different things (a merged item's landings differ in what its reroll erases) are rows of their own.
    gsig_id = {}
    goal_sig = []
    for r in goal_rows:
        sg = signature(r)
        if sg not in gsig_id:
            gsig_id[sg] = len(gsig_id)
        goal_sig.append(gsig_id[sg])
    gsig_rows = {}
    for gi, sg in enumerate(goal_sig):
        gsig_rows.setdefault(sg, goal_rows[gi])
    kfine = {}

    def kernel_fine(k):
        if k not in kfine:
            a_, e_ = int(kptr[k]), int(kptr[k + 1])
            t = defaultdict(float)
            for d, p in zip(ksucc[a_:e_].tolist(), kprob[a_:e_].tolist()):
                t[(-1, goal_sig[d - m]) if d >= m else (int(block[d]), int(sig_of[d]))] += p
            kfine[k] = t
        return kfine[k]

    fine = {}
    for b in steps:
        t = defaultdict(float)
        if b == BUY:
            t[(-2, int(block[0]), int(sig_of[0]))] += 1.0 / item_visits[BUY]
            src = [(i, w[i] / item_visits[BUY]) for i in members.get(BUY, [])]
        else:
            tot = sum(w[i] for i in members[b])
            src = [(i, (w[i] / tot) if tot > 0 else 1.0 / len(members[b])) for i in members[b]]
        for i, wt in src:
            k = int(kern[i])
            if k < 0 or wt == 0:
                continue
            for (d, t_), p in kernel_fine(k).items():
                t[(int(sig_of[i]) if b != BUY else -2, d, t_)] += wt * p
        fine[b] = t

    # what an action always gives: the named rows every landing of every use of that action holds, but rows of the item it was used on
    # that are fractured (an essence's own mod; a fractured mod is kept, not given)
    # A row the item already held before the use tells nothing (a lock or a fractured mod keeps it): it counts as possible for that use;
    # a row counts as given only if at least one use landed it on an item that lacked it.
    always_of, given_of = {}, defaultdict(set)
    for b, st in steps.items():
        if st["kind"] not in REROLL_KINDS:
            continue
        lands = [gsig_rows[t_] if d == -1 else srows[t_] for (_, d, t_) in fine[b]]
        keys = [set(x["key"] for x in rows_flat(r) if x["source"] != "fractured") for r in lands]
        held = set(x["key"] for x in rows_flat(rep_rows[b][0]))
        got = set.intersection(*keys) if keys else set()
        given_of[st["label"]] |= got - held
        got |= held
        always_of[st["label"]] = got if st["label"] not in always_of else always_of[st["label"]] & got
    for lab in always_of:
        always_of[lab] &= given_of[lab]
    rowmap = {x["key"]: x for r in list(srows) + list(gsig_rows.values()) for x in rows_flat(r)}

    out_steps = []
    for b in sorted(steps, key=lambda b: number[b]):
        st = steps[b]
        on_r = rep_rows[b][0]
        reroll = st["kind"] in REROLL_KINDS
        keeps, always = [], []
        if reroll:
            lands = [gsig_rows[t_] if d == -1 else srows[t_] for (_, d, t_) in fine[b] if d != b]
            in_all = set.intersection(*[set(x["key"] for x in rows_flat(r)) for r in lands]) if lands else set()
            always = [rowmap[k] for k in sorted(always_of.get(st["label"], set()) & in_all)]
            ak = {x["key"] for x in always}
            keeps = [x for x in rows_flat(on_r) if x["key"] in in_all and x["key"] not in ak]
        if st["kind"] == "essence" and not always:
            # the mod the essence forces, from the game's rule for this base (the plan may count it only as an unwanted mod)
            fr = essence_row(data, reader, st["game"], ab.base_id)
            if fr is not None:
                always = [fr]
        rows_out = defaultdict(lambda: {"chance": 0.0, "views": set()})
        folded_views = defaultdict(set)  # S (dispatcher 2026-11-25): the concrete items behind a folded row, for the look-alike fit test
        # S: a folded landing that looks like a landing of this step onto a drawn card (equal view) yet goes elsewhere is told apart by what
        # the player sees on it: the unwanted mods ("рандомный") whose family every such folded item holds and no such drawn item holds
        vk_drawn = defaultdict(set)
        for (_sg, _d, _t), _p in fine[b].items():
            if _d >= 0 and _d in drawn:
                vk_drawn[view_key(srows[_t])].add(_d)
        _fam_cache = {}

        def families(vk, ds):
            """per state landing from this step's item into blocks `ds` with view `vk`: the set of (side, family) of its unwanted mods"""
            key = (vk, tuple(sorted(ds)))
            if key not in _fam_cache:
                if "_index" not in _fam_cache:  # once per step: (landing block, its view) -> the landings' unwanted families
                    idx = defaultdict(set)
                    succ = set()
                    for k in {int(kern[i]) for i in members.get(b, [])}:
                        if k >= 0:
                            succ.update(x for x in ksucc[kptr[k]:kptr[k + 1]].tolist() if x < m)
                    for s2 in succ:
                        sg2 = int(sig_of[s2])
                        if sg2 not in _vk_of:
                            _vk_of[sg2] = view_key(srows[sg2])
                        if s2 not in _fam_state:
                            r2 = state_rows(states[s2])
                            _fam_state[s2] = frozenset((sd, x["family"]) for sd in ("prefix", "suffix") for x in r2[sd] if x.get("family") and x["text"] == "any mod")
                        idx[(int(block[s2]), _vk_of[sg2])].add(_fam_state[s2])
                    _fam_cache["_index"] = idx
                idx = _fam_cache["_index"]
                _fam_cache[key] = [f for d in sorted(ds) for f in idx.get((d, vk), ())]
            return _fam_cache[key]
        fold = 0.0
        fold_cost = 0.0
        folded_rows = defaultdict(float)
        folded_part = defaultdict(float)  # K: per row, per folded item: a row of several items is no single outcome above the fold line
        folded_holds = {}
        folded_exits = defaultdict(lambda: defaultdict(float))
        folded_acts = defaultdict(float)
        folded_by = defaultdict(lambda: defaultdict(float))  # per row: expected uses of each action in its folded items
        folded_money = defaultdict(float)  # per row: what a craft spends in its folded items (chance-weighted, per use of this step)
        folded_val = defaultdict(float)  # the cost to finish of the folded items of a row (chance-weighted): tells look-alikes that go on alike
        for (sg, d, t_), p in fine[b].items():
            src_r, hide = anon(srows[sg], on_r, with_hidden=True) if sg >= 0 else (on_r, Counter())
            if reroll:  # a reroll rolls the hidden rows anew: nothing of them stays hidden in what it lands on
                hide = Counter()
            if d != -1 and d not in drawn:
                fold += p
                fold_cost += item_visits[b] * p * hf[d]
                to_r = srows[t_]
                if reroll:
                    kk = {x["key"] for x in keeps} | {x["key"] for x in always}
                    ch = [op("reroll", keeps=keeps, always=always, got=[x for x in rows_flat(to_r) if x["wanted"] and x["key"] not in kk])]
                    if True:  # a folded item is one exact state: say its unwanted mods, so that the folded row never reads like a drawn row
                        # of the step that went elsewhere (agent 7: R24 step 3 "нужного нет" twice); S (dispatcher 2026-11-25): also where its
                        # next action rerolls again (R10 "выпало Life T2+" with a random prefix and two random suffixes read as card 3's row)
                        ch[0]["junk"] = {side: sum(1 for x in to_r[side] if x["text"] == "any mod" and x["source"] != "fractured") for side in ("prefix", "suffix")}
                        ch[0]["veiled"] = {side: sum(1 for x in to_r[side] if x["source"] == "veiled") for side in ("prefix", "suffix")}  # a veiled mod is seen: part of the row (H61)
                        ch[0]["junk_tag"] = {side: dict(Counter(x["tag"] for x in to_r[side] if x["text"] == "any mod" and x["source"] != "fractured" and x.get("tag"))) for side in ("prefix", "suffix")}
                else:
                    ch = row_diff(src_r, hidden_as_any(to_r, hide))
                vk = view_key(to_r)
                if vk_drawn.get(vk):
                    mine, theirs = families(vk, {d}), families(vk, vk_drawn[vk])
                    tell = (frozenset.intersection(*mine) - frozenset().union(*theirs)) if mine else frozenset()
                    if tell:
                        ch = ch + [{"op": "reveal", "rows": [{"side": sd, "family": f} for sd, f in sorted(tell)], "row": None, "keeps": [], "always": [], "got": [], "count": 1, "value": None}]
                act = act_of_block.get(d)
                then = (action_kind(labels[act])[0], craft_name(labels[act])) if act is not None and labels[act] else ("buy", "")
                folded_rows[(json.dumps(ch, sort_keys=True), then)] += p
                folded_part[(json.dumps(ch, sort_keys=True), then, d)] += p
                folded_views[(json.dumps(ch, sort_keys=True), then)].add(view_key(srows[t_]))
                # J: what wanted progress the outcome item holds (wanted rows at their tier, not fractured): a folded row's way back to the
                # board is "заново" exactly when the card it comes back to lacks some of it (finish._exit_mark), whatever card it starts on
                hk = {x["key"] for x in rows_flat(to_r) if x["wanted"] and not x["any"] and x["tier"]["tag"] != "below" and x["source"] != "fractured"}
                fk_ = (json.dumps(ch, sort_keys=True), then)
                folded_holds[fk_] = hk if fk_ not in folded_holds else folded_holds[fk_] & hk
                folded_acts[(json.dumps(ch, sort_keys=True), then)] += p * fsteps.get(d, 1.0)
                folded_val[(json.dumps(ch, sort_keys=True), then)] += p * float(vals[d])
                folded_money[(json.dumps(ch, sort_keys=True), then)] += p * hf[d]
                for nm, fk in fsteps_by.items():
                    if fk.get(d):
                        folded_by[(json.dumps(ch, sort_keys=True), then)][nm] += p * fk[d]
                for x, q in fexit.get(d, {}).items():
                    folded_exits[(json.dumps(ch, sort_keys=True), then)][x] += p * q
                continue
            dest_definite = False
            if d == -1:
                to_r, cls, to = hidden_as_any(gsig_rows[t_], hide), "goal", "goal"
            else:
                # into an item a reroll comes next on, the landing is said as it is (what it holds is about to be rerolled); into an
                # item that stands for several, as that card draws it
                to_r = hidden_as_any(srows[t_], hide)
                dest_definite = block_kind(d) not in REROLL_KINDS
                if dest_definite and d != b:  # said as the destination's card draws it (a row it does not name is an unwanted mod there)
                    to_r = anon(to_r, rep_rows[d][0], keep=Counter(x["key"] for x in rows_flat(src_r)))
                to = iid[d]
                cls = "again" if d == b else "rebuy" if d == BUY else "next" if vals[d] < vals[b] + 1e-6 * max(1.0, abs(vals[b])) else "back"  # equal up to float noise is no step back
            if cls == "again" and not reroll:
                ch = []
            elif cls == "again":  # a reroll that rolled what its own card stands for: the row says what was rolled (agent 7, NOTES 10)
                kk = {x["key"] for x in keeps} | {x["key"] for x in always}
                ch = [op("reroll", keeps=keeps, always=always, got=[x for x in rows_flat(to_r) if x["wanted"] and x["key"] not in kk])]
                if any(g["tier"]["tag"] != "below" for g in ch[0]["got"]):
                    ch[0]["junk"] = {side: sum(1 for x in to_r[side] if x["text"] == "any mod" and x["source"] != "fractured") for side in ("prefix", "suffix")}
                    ch[0]["veiled"] = {side: sum(1 for x in to_r[side] if x["source"] == "veiled") for side in ("prefix", "suffix")}  # a veiled mod is seen: part of the row (H61)
                    ch[0]["junk_tag"] = {side: dict(Counter(x["tag"] for x in to_r[side] if x["text"] == "any mod" and x["source"] != "fractured" and x.get("tag"))) for side in ("prefix", "suffix")}
            elif cls == "rebuy":
                ch = ([] if st["kind"] in REROLL_KINDS else row_diff(src_r, hidden_as_any(srows[t_], hide))) + [op("rebuy")]
            elif st["kind"] == "buy":
                ch = [op("buy", got=[x for x in rows_flat(to_r) if x["wanted"]])]
            elif reroll:
                kk = {x["key"] for x in keeps} | {x["key"] for x in always}
                ch = [op("reroll", keeps=keeps, always=always, got=[x for x in rows_flat(to_r) if x["wanted"] and x["key"] not in kk])]
                if d != -1 and (dest_definite or any(g["tier"]["tag"] != "below" for g in ch[0]["got"])):
                    # the unwanted mods it rolled, where the card it lands on counts them, or where it rolled a wanted mod at its tier and is
                    # rerolled all the same (they are why: agent 7, R08/R09 "выпало ES T1" into the reroll card)
                    ch[0]["junk"] = {side: sum(1 for x in to_r[side] if x["text"] == "any mod" and x["source"] != "fractured") for side in ("prefix", "suffix")}
                    ch[0]["veiled"] = {side: sum(1 for x in to_r[side] if x["source"] == "veiled") for side in ("prefix", "suffix")}  # a veiled mod is seen: part of the row (H61)
                    ch[0]["junk_tag"] = {side: dict(Counter(x["tag"] for x in to_r[side] if x["text"] == "any mod" and x["source"] != "fractured" and x.get("tag"))) for side in ("prefix", "suffix")}
            else:
                ch = row_diff(src_r, to_r)
            ck = json.dumps(ch, sort_keys=True)
            o = rows_out[(to, cls, ck)]
            o["chance"] += p
            if d != -1:
                o["views"].add(view_key(srows[t_]))
            o.update({"to": to, "class": cls, "change": ch})
        outcomes = []
        for o in rows_out.values():
            lost = cls_lost(o, on_r)
            outcomes.append({"chance": o["chance"], "to": o["to"], "class": o["class"], "change": o["change"], "lost": lost, "own_card": False,
                             "views": [view_dict(v) for v in sorted(o["views"])]})
        order = {"goal": 0, "next": 1, "back": 2, "rebuy": 3, "again": 4}
        outcomes.sort(key=lambda o: (order[o["class"]], -o["chance"]))
        adds = None
        if not reroll and st["kind"] not in ("buy",):
            moved = [o for o in outcomes if o["class"] != "again"]
            added = [[c["row"] for c in o["change"] if c["op"] == "add" and c["row"] and c["row"]["source"] in ("crafted", "metamod")] for o in moved]
            common = set(x["key"] for x in added[0]) if added else set()
            for a_ in added[1:]:
                common &= set(x["key"] for x in a_)
            if common:
                adds = next(x for x in added[0] if x["key"] in common)
        uses = float(item_visits[b])
        folded_max = defaultdict(float)
        for (ck2, th2, _d), q in folded_part.items():
            folded_max[(ck2, th2)] = max(folded_max[(ck2, th2)], q)
        out_steps.append({
            "id": f"s{number[b]}", "n": number[b], "on": iid[b],
            "action": {"kind": st["kind"], "game_name": st["game"], "label": st["label"], "price_each_chaos": float(price[b]), "inputs": [{"name": st["game"], "count": 1}], "adds": adds},
            "uses_per_craft": uses, "cost_per_craft": float(st["cpc"]), "keeps": keeps, "always": always,
            "outcomes": outcomes,
            "folded": {"chance": fold, "cost_per_craft": float(fold_cost), "actions_per_craft": uses * float(sum(folded_acts.values())), "items": len({d for (_, d, _) in fine[b] if d != -1 and d not in drawn}),
                       "rows": [{"chance": p, "max_part": folded_max.get((ck, th), p), "change": json.loads(ck), "then": {"kind": th[0], "game_name": th[1]}, "actions": folded_acts[(ck, th)] / p if p else 1.0,
                          "to_finish": folded_val[(ck, th)] / p if p else None,
                          "spend": folded_money[(ck, th)] / p if p else 0.0,
                          "holds": sorted(folded_holds.get((ck, th), ())),
                          "views": [view_dict(v) for v in sorted(folded_views[(ck, th)])],
                          "acts_by": {nm: q / p for nm, q in sorted(folded_by[(ck, th)].items(), key=lambda kv: -kv[1])} if p else {},
                          "exits": {("goal" if x == -1 else iid.get(x, "rebuy" if x == BUY else str(x))): q for x, q in sorted(folded_exits[(ck, th)].items(), key=lambda kv: -kv[1])}}
                                for (ck, th), p in sorted(folded_rows.items(), key=lambda kv: -kv[1])]} if fold > 0 else None,
        })

    # ---- a blocking bench craft says what it is for (#1629): a crafted mod the goal does not want that the plan removes later stands in
    # the family of the natural mods of its group that roll on the base, so the next action cannot roll them (SCHEMA Step.blocks)
    natural = [data.mods[i] for i in sorted(drawable_mod_ids(data, start_item))]  # by id: a family's first text is the same on every run (#1818)
    walked = getattr(plan.policy, "walked", None) if plan.lumped else None

    def state_at(d):
        return goals[d - m] if d >= m else states[d]

    def gains(base, table):
        """{wanted row key: chance} the action's table gives that `base` lacks (a wanted mod at its tier), and the rows by key."""
        held = {x["key"] for x in rows_flat(state_rows(base))}
        out, rows = defaultdict(float), {}
        for st_, p in table:
            for x in rows_flat(state_rows(st_)):
                if x["wanted"] and x["tier"]["tag"] != "below" and x["source"] != "crafted" and x["key"] not in held:
                    out[x["key"]] += p
                    rows[x["key"]] = x
        return out, rows

    def without_table(state, label):
        """The plan's own table of `label` on `state` from the walked graph (every action the plan weighed there), or None."""
        if walked is None or state not in walked.index:
            return None
        g, gi = walked.graph, walked.index[state]
        for a in range(int(g.act_ptr[gi]), int(g.act_ptr[gi + 1])):
            if walked.offers[int(g.act_tag[a])].label == label:
                k = int(g.act_kernel[a])
                lo, hi = int(g.k_ptr[k]), int(g.k_ptr[k + 1])
                return [(walked.states[int(t)], float(p)) for t, p in zip(g.k_succ[lo:hi].tolist(), g.k_prob[lo:hi].tolist())]
        return None

    def bench_block(b):
        """What the bench step of block `b` blocks: the natural mods of the crafted mod's group that roll on the base (by text), and where
        the plan weighed the next action on the same state without the craft, the wanted row whose chance the craft raises most."""
        fam, nxt, X, Y, tot, rows = {}, None, defaultdict(float), defaultdict(float), 0.0, {}
        for i in np.flatnonzero(block == b).tolist():
            k = int(kern[i])
            if k < 0:
                continue
            wt = float(w[i]) or 1e-12
            for d, p in zip(ksucc[kptr[k]:kptr[k + 1]].tolist(), kprob[kptr[k]:kptr[k + 1]].tolist()):
                j = state_at(int(d))
                new = Counter(sl for sl in j.slots if sl.crafted) - Counter(sl for sl in states[i].slots if sl.crafted)
                for sl in new:
                    mod = data.mods.get(sl.kind)
                    if mod is None:
                        continue
                    for nm in natural:
                        if nm.generation_type == mod.generation_type and set(nm.families) & set(mod.families):
                            fam.setdefault(short_text(mod_text(nm)), mod_text(nm))
                if int(d) >= m or int(kern[int(d)]) < 0 or labels[int(key[int(d)])] is None:
                    continue
                lab = labels[int(key[int(d)])]
                nxt = nxt or action_kind(lab)
                k2 = int(kern[int(d)])
                with_t = [(state_at(int(t)), float(q)) for t, q in zip(ksucc[kptr[k2]:kptr[k2 + 1]].tolist(), kprob[kptr[k2]:kptr[k2 + 1]].tolist())]
                wo_t = without_table(states[i], lab)
                if wo_t is None:
                    continue
                gx, rx = gains(j, with_t)
                gy, ry = gains(states[i], wo_t)
                rows.update(rx), rows.update(ry)
                tot += wt * p
                for kk in set(gx) | set(gy):
                    X[kk] += wt * p * gx.get(kk, 0.0)
                    Y[kk] += wt * p * gy.get(kk, 0.0)
        out = {"family": list(fam.values()), "next": None, "wanted": None, "with": None, "without": None}
        if tot > 0 and X:
            kk = max(X, key=lambda q: X[q] - Y[q])
            if X[kk] > Y[kk] + 1e-9:
                out.update({"next": {"kind": nxt[0], "game_name": nxt[1]}, "wanted": rows[kk], "with": X[kk] / tot, "without": Y[kk] / tot})
        return out

    item_keys = {it["id"]:{x["key"] for x in rows_flat({"prefix": it["prefixes"], "suffix": it["suffixes"]})} for it in items}
    removed = set().union(*[item_keys.get(s["on"], set()) for s in out_steps if s["action"]["kind"] == "remove_crafted"])
    by_b = {f"s{number[b]}": b for b in steps}
    for s in out_steps:
        a = s["action"]
        if a["kind"] == "bench" and a["adds"] and a["adds"]["source"] == "crafted" and not a["adds"]["wanted"] and a["adds"]["key"] in removed:
            s["blocks"] = bench_block(by_b[s["id"]])

    # ---- layout: spine, own cards (tree children, at most OWN_CARDS per step), columns
    spine_ids = [f"s{number[b]}" for b in spine if b in steps]
    own = defaultdict(list)
    for b, pb in parent.items():
        own[pb].append(b)
    own_cards = {}
    for pb, kids in own.items():
        kids = sorted(kids, key=lambda d: -steps[pb]["outs"].get(d, 0.0))
        own_cards[f"s{number[pb]}"] = [iid[d] for d in kids[:OWN_CARDS]]
    by_step = {s["id"]: s for s in out_steps}
    for sid, ids in own_cards.items():
        for o in by_step[sid]["outcomes"]:
            if o["to"] in ids:
                o["own_card"] = True
    columns = {}
    col = [0]

    def place(b, c):
        columns[iid[b]] = c
        kids = [d for d in own.get(b, []) if d not in spine]
        for j, d in enumerate(sorted(kids, key=lambda d: number[d])):
            if d in columns:
                continue
            if c == 0 or j > 0:
                col[0] += 1
                place(d, col[0])
            else:
                place(d, c)

    for b in spine:
        columns[iid[b]] = 0
    for b in spine:
        place(b, 0)
    for it in items:
        columns.setdefault(it["id"], 0)

    # ---- the plan's finish steps (#1234: catalysts, Blessed Orbs): each a drawn step after the last mod step, on the item every mod asked is
    # on, leading to the goal; the goal card shows the finished item (SCHEMA Step.finish, Item.properties)
    goal_props, goal_implicits = add_finish_steps(plan, data, start_item, forced, rows_of, target, target_rows, items, out_steps, spine_ids, own_cards, columns)
    for it in items:  # a finish card is the finished item: the target's groups ("one of") and the base's influences, as the target draws them
        if it.get("finish_card"):
            it["groups"] = target_groups
            it["influences"] = next((x["influences"] for x in items if x.get("kind") in ("start", "item") and not x.get("finish_card")), [])
    target_rows["implicits"] = goal_implicits

    proof = proof_of(plan)
    status ="proved" if proof.how == EXACT or (proof.how == PROVED_WITHIN and (proof.gap or 0) <= 0.01) else "best_found"
    mean = sum(s["cost_per_craft"] for s in out_steps) + sum((s["folded"] or {}).get("cost_per_craft", 0.0) for s in out_steps)
    page_mean = start_price + float(np.dot(w, cost))
    _gr = sorted({g_.get("rarity") for g_ in goal_rows if g_.get("rarity")})
    goal_item = {"id": "goal", "n": None, "kind": "goal", "base": target.name, "rarity": _gr[0] if len(_gr) == 1 else ("Rare" if "Rare" in _gr else _gr[-1]),
                 "item_level": plan.target.item_level,  # one rarity always (owner 2026-11-25); finished at several: the rarer, stats.goal_rarities says so
                 "goal_rarities": _gr,
                 "influences": [], "implicits": target_rows["implicits"], "prefixes": target_rows["prefix"], "suffixes": target_rows["suffix"],
                 "offer": [], "imprints": 0, "unopened": False, "visits_per_craft": 1.0, "to_finish_chaos": 0.0, "rank": len(items), "states": len(goals), "hidden_spread": 0.0,
                 "groups": target_groups, "properties": goal_props}
    # 2026-11-30 (coordinator): the finished item is drawn as the items the plan ends with: besides the wanted mods, the random mods the
    # finished items hold, per side, as every other card draws them (in every finished item: "рандомный"; in some: "рандомный или
    # пусто"; in none: "пусто"). Only where the target has no "k of n" groups (their rows already stand for open slots).
    if goals and not target_groups:
        for side in ("prefix", "suffix"):
            rows_t = goal_item[side + "es"]
            named_t = [r for r in rows_t if not r["any"]]
            cap_side = len(rows_t)
            ns = [sum(1 for r in g_[side] if r["any"] and r["text"] != "empty" and r.get("source") != "fractured") for g_ in goal_rows]
            lo, hi = min(ns), max(ns)
            if cap_side < len(named_t) + hi:
                continue
            mk = lambda t: {"side": side, "text": t, "tier": {"tag": "", "roll_min": None, "essence": None}, "source": None, "wanted": False, "any": True, "key": f"{side}|{t}||"}
            goal_item[side + "es"] = named_t + [mk("any mod")] * lo + [mk("any mod or empty")] * (hi - lo) + [mk("empty")] * (cap_side - len(named_t) - hi)
        goal_item["finished_rows"] = True
    # the plan's whole mean as its page says it: the start item, the mods and the finishes (the socket finish too, which no step draws yet)
    plan_mean = start_price + float(plan.total_mean)
    board = {
        "schema": "craftboard/1",
        "craft": craft,
        "source": {"plan": str(source), "code": git_head(), "built": datetime.now(timezone.utc).isoformat(timespec="seconds")},
        "target": goal_item,
        "generated": bool(generated),  # audit 114 (2): a target the program generated, not a player's item
        # audit 113 (1): what the player buys, its price and where the price is from (a stand-in of ours, or the market's own figure)
        "start_buy": {"name": plan.start_price.name, "chaos": float(plan.start_price.chaos), "source": plan.start_price.source,
                      "taken_for": getattr(plan.start_price, "taken_for", None),
                      "stand_in": (plan.start_price.source or "") in ("hand-set", "given on the command line") or "stand" in (plan.start_price.source or "")},
        "proof": {"status": status, "gap": proof.gap},
        "mean_chaos": mean,
        "items": items,
        "steps": out_steps,
        "layout": {"spine": spine_ids, "rank": {it["id"]: it["rank"] for it in items}, "own_cards": own_cards, "columns": columns},
        "stats": {
            "states": m, "goal_states": len(goals), "items_all": int(nblocks), "items_drawn": len(items), "steps": len(out_steps), "folded_items": len(folded),
            "max_hidden_spread": float(max((it["hidden_spread"] for it in items), default=0.0)), "page_mean": page_mean, "plan_mean": plan_mean,
            "finish_steps": sum(1 for s in out_steps if s.get("finish")), "solved": bool(done.solved),
            "peak_mb": _peak_mb(),
            "big_row_needs": big_row_needs,
            "fold_line_needs": fold_line_needs,
            # for the owner (agent 19): how many item cards would hold 99% of the plan's item visits (the likeliest items first)
            "cards_for_999": int(np.searchsorted(np.cumsum(np.sort(np.delete(item_visits, BUY))[::-1]), 0.999 * float(np.delete(item_visits, BUY).sum())) + 1),
            "main_path": None,
            "reroll_loop": False, "loop_cards": 0,
            "merge": dict(merge_report, hidden_pairs=[dict(p_, cards=[iid.get(c_) for c_ in p_["cards"]]) for p_ in merge_report.pop("hidden_pairs_blocks", [])]),
            "cards_for_99": int(np.searchsorted(np.cumsum(np.sort(np.delete(item_visits, BUY))[::-1]), 0.99 * float(np.delete(item_visits, BUY).sum())) + 1),
            # B: what the purchase is (check I33): the rarity bought, whether its free slots are unknown (the trade search names only
            # `named`), the named rows' keys and the card the opened purchase is drawn on
            "start": {"rarity": srows[int(sig_of[0])]["rarity"], "bought_free": bool(srows[int(sig_of[0])].get("bought_free")),
                      "unopened": bool(srows[int(sig_of[0])]["unopened"]),
                      "named": [x["key"] for sd in ("prefix", "suffix") for x in srows[int(sig_of[0])][sd] if x["text"] not in ("empty", "any mod or empty")],
                      "card": iid.get(start_b)},
            # the mean number of actions of one craft (the summary card, I31): the first purchase, every action of the plan's chain (each
            # visit of a state is one action; a rebuy is one), every finish use
            "actions_plan": 1.0 + float(w.sum()) + sum(s["uses_per_craft"] for s in out_steps if s.get("finish")),
        },
    }
    return finish.finish(json.loads(json.dumps(board)))  # on a copy: no row object is shared between a card and a step


def _peak_mb() -> float | None:
    """The process's peak memory in MB (Linux and macOS); None where the system does not say it (Windows)."""
    try:
        import resource
    except ImportError:
        return None
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def add_finish_steps(plan, data, start_item, forced, rows_of, target, target_rows, items, out_steps, spine_ids, own_cards, columns):
    """Draw the plan's finish steps (`Plan.finish_steps`, #1234): finish k is a step on a card of its own (the item every mod asked is on,
    with the finishes before k done), its outcomes "done" (to the next finish card, the last to the goal) and "again". Every outcome of a
    mod step into the goal is moved onto the first finish card; every item's cost to finish grows by the finishes' cost. A finish step that
    has one chance per use (a Blessed Orb's) says it; a chain of several states (the catalysts' quality) is said by its mean-equivalent
    chance 1/uses (`finish.chance_exact` false). Returns the goal card's finish properties and its implicit rows."""
    fins = tuple(getattr(plan, "finish_steps", ()) or ())

    def card_after(k):  # the target card with the first k finishes done (quality, implicits as asked)
        kinds = {f.kind for f in fins[:k]}
        asked = plan.asked_target
        t = replace(plan.target, quality=asked.quality if "quality" in kinds else plan.target.quality,
                    implicits=asked.implicits if "implicit" in kinds else plan.target.implicits)
        return card_of_target(data, t, start_item, forced)

    base_props = set(target.properties)
    cards = [card_after(k) for k in range(len(fins) + 1)]
    props = [[p for p in c.properties if p not in base_props] for c in cards]
    impl = [[rows_of.row(s, "implicit") for s in c.implicits] for c in cards]
    if not fins:
        return props[0], impl[0]
    total = sum(f.value for f in fins)
    for it in items:
        it["to_finish_chaos"] += total
    base = items[0]
    ids = [f"f{k + 1}" for k in range(len(fins))]
    n0 = max(it["n"] for it in items)
    # the spine's last mod step that lands on the goal: the first finish card hangs off it (its card beside that step's list)
    last_mod = next((sid for sid in reversed(spine_ids) if any(o["to"] == "goal" for s in out_steps if s["id"] == sid for o in s["outcomes"])), None)
    for k, f in enumerate(fins):
        remaining = sum(x.value for x in fins[k:])
        items.append({
            "id": ids[k], "n": n0 + k + 1, "kind": "item", "base": base["base"], "rarity": "Rare", "item_level": base["item_level"],
            "influences": [], "implicits": impl[k], "prefixes": target_rows["prefix"], "suffixes": target_rows["suffix"], "offer": [], "imprints": 0, "imprint_of": [], "unopened": False,
            "visits_per_craft": 1.0, "to_finish_chaos": remaining, "rank": 0, "states": 0, "variants": [], "hidden_spread": 0.0,
            "properties": props[k], "finish_card": True,
        })
    # every mod outcome into the goal lands on the first finish card (the item every mod asked is on)
    for s in out_steps:
        moved = False
        for o in s["outcomes"]:
            if o["to"] == "goal":
                o["to"], o["class"], moved = ids[0], "next", True
        if moved:
            # the rows into the finish card are one row, as the goal's were: "every mod asked is on" said by the likeliest landings
            into = sorted((o for o in s["outcomes"] if o["to"] == ids[0]), key=lambda o: -o["chance"])
            if len(into) > 1:
                from . import _words as W
                one = dict(into[0], chance=sum(o["chance"] for o in into), lost=any(o["lost"] for o in into))
                texts = list(dict.fromkeys(W.outcome_words(o) for o in into))
                if len(texts) > 1:
                    acc = defaultdict(float)
                    for o in into:
                        acc[W.outcome_words(o)] += o["chance"]
                    at = [w for w, _ in sorted(acc.items(), key=lambda kv: -kv[1]) if w]
                    one.update(merged=True, alt_texts=at, alt_words=W.alt_words(at), alt_list=W.alt_list([(o["chance"], W.outcome_words(o)) for o in into]))
                s["outcomes"] = [o for o in s["outcomes"] if o["to"] != ids[0]] + [one]
            order = {"goal": 0, "next": 1, "back": 2, "rebuy": 3, "again": 4}
            s["outcomes"].sort(key=lambda o: (order[o["class"]], -o["chance"]))
        for r in (s.get("folded") or {}).get("rows", []):
            if "goal" in r["exits"]:
                r["exits"] = {(ids[0] if x == "goal" else x): q for x, q in r["exits"].items()}
    for k, f in enumerate(fins):
        exact = f.chance is not None
        p = float(f.chance) if exact else 1.0 / float(f.uses)
        gained = [x for x in props[k + 1] if x not in props[k]] + [r["text"] for r in impl[k + 1] if r["key"] not in {y["key"] for y in impl[k]}]
        to = ids[k + 1] if k + 1 < len(fins) else "goal"
        outs = [{"chance": p, "to": to, "class": "goal" if to == "goal" else "next",
                 "change": [op("finish", value="; ".join(gained) or f.goal)], "lost": False, "own_card": to != "goal"}]
        if p < 1.0:
            outs.append({"chance": 1.0 - p, "to": ids[k], "class": "again", "change": [], "lost": False, "own_card": False})
        out_steps.append({
            "id": f"s{n0 + k + 1}", "n": n0 + k + 1, "on": ids[k],
            "action": {"kind": "finish", "game_name": f.label, "label": f.label, "price_each_chaos": float(f.priced.cost),
                       "inputs": [{"name": f.label, "count": 1}], "adds": None, "until": "; ".join(gained) or f.goal},
            "uses_per_craft": float(f.uses), "cost_per_craft": float(f.value), "keeps": [], "always": [],
            "outcomes": outs, "folded": None,
            "finish": {"kind": f.kind, "goal": f.goal, "chance_exact": exact, "approximate": f.approximate},
        })
        spine_ids.append(f"s{n0 + k + 1}")
        columns[ids[k]] = 0
    if last_mod:
        own_cards[last_mod] = [ids[0]] + [x for x in own_cards.get(last_mod, []) if x != ids[0]][:OWN_CARDS - 1]
        for s in out_steps:
            if s["id"] == last_mod:
                for o in s["outcomes"]:
                    o["own_card"] = o["to"] in own_cards[last_mod]
    for k in range(len(fins) - 1):
        own_cards[f"s{n0 + k + 1}"] = [ids[k + 1]]
    for rank, it in enumerate(sorted(items, key=lambda it: (-it["to_finish_chaos"] if it["kind"] != "buy" else -math.inf, it["n"]))):
        it["rank"] = rank
    return props[-1], impl[-1]


def remap(t, b, r):
    """b's table with b itself read as r (two reroll items compared as if merged)."""
    out = defaultdict(float)
    for d, p in t.items():
        out[r if d == b else d] += p
    return out


def reaches_goal(drawn, btab):
    good = set()
    changed = True
    while changed:
        changed = False
        for b in drawn:
            if b in good:
                continue
            if any((d == -1 or (d in good)) for d in btab[b] if d != b):
                good.add(b)
                changed = True
    return good


def folded_cost(folded, btab, price):
    """h[f] = price[f] + sum over folded f' of T[f][f'] h[f']: what a craft spends from folded item f until it is on a drawn item or done."""
    if not folded:
        return {}
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl

    idx = {b: i for i, b in enumerate(folded)}
    rows, cols, vals = [], [], []
    for b in folded:
        for d, p in btab[b].items():
            if d in idx:
                rows.append(idx[b]); cols.append(idx[d]); vals.append(p)
    n = len(folded)
    A = sp.identity(n, format="csr") - sp.csr_matrix((vals, (rows, cols)), shape=(n, n))
    x = spl.spsolve(A.tocsc(), np.array([price[b] for b in folded]))
    x = np.atleast_1d(x)
    return {b: float(x[idx[b]]) for b in folded}


def folded_exit(folded, btab):
    """For each folded item: the chance that a craft leaving it is next on each drawn item (or done, -1) before any other drawn item
    (absorption of the chain restricted to the folded items)."""
    if not folded:
        return {}
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl

    idx = {b: i for i, b in enumerate(folded)}
    rows, cols, vals = [], [], []
    exits = sorted({d for b in folded for d in btab[b] if d not in idx})
    eidx = {d: j for j, d in enumerate(exits)}
    R = np.zeros((len(folded), len(exits)))
    for b in folded:
        for d, p in btab[b].items():
            if d in idx:
                rows.append(idx[b]); cols.append(idx[d]); vals.append(p)
            else:
                R[idx[b], eidx[d]] += p
    n = len(folded)
    A = sp.identity(n, format="csr") - sp.csr_matrix((vals, (rows, cols)), shape=(n, n))
    X = spl.spsolve(A.tocsc(), R) if len(exits) else np.zeros((n, 0))
    X = np.asarray(X.todense() if hasattr(X, "todense") else X).reshape(n, len(exits))
    return {b: {d: float(X[idx[b], eidx[d]]) for d in exits if X[idx[b], eidx[d]] > 1e-9} for b in folded}


def block_to_finish(btab, price, n):
    """h = price + T h over the items (goal 0): the expected cost to finish from each item under the plan."""
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl

    rows, cols, vals = [], [], []
    for b in range(n):
        for d, p in btab[b].items():
            if d >= 0:
                rows.append(b); cols.append(d); vals.append(p)
    A = sp.identity(n, format="csr") - sp.csr_matrix((vals, (rows, cols)), shape=(n, n))
    x = np.atleast_1d(spl.spsolve(A.tocsc(), np.asarray(price, dtype=float)))
    return np.where(np.isfinite(x), x, 1e18)


def to_finish(chain, kptr, ksucc, kprob, kern, cost):
    """The expected cost to finish from each state under the plan: h = cost + P h (goal 0), solved by sparse LU on the chain read through
    its kernels (a state's row is its kernel's, never copied for all states at once when the system is large)."""
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl

    m = chain.m
    rows, cols, vals = [], [], []
    for i in range(m):
        k = int(kern[i])
        if k < 0:
            continue
        a, b = int(kptr[k]), int(kptr[k + 1])
        d = ksucc[a:b]
        p = kprob[a:b]
        sel = d < m
        rows.append(np.full(int(sel.sum()), i)); cols.append(d[sel]); vals.append(p[sel])
    if rows:
        R = np.concatenate(rows); C = np.concatenate(cols); V = np.concatenate(vals)
    else:
        R = C = np.zeros(0, dtype=np.int64); V = np.zeros(0)
    A = sp.identity(m, format="csr") - sp.csr_matrix((V, (R, C)), shape=(m, m))
    c = np.where(kern >= 0, cost, 0.0)
    try:
        x = spl.spsolve(A.tocsc(), c)
    except Exception:  # a singular system (a state that cannot finish): no ranks from it
        x = np.zeros(m)
    x = np.where(np.isfinite(x), x, 1e18)
    return np.atleast_1d(x)


def offer_row(data, reader, entry) -> dict:
    mod = data.mods.get(entry.mod_id)
    text = mod_text(mod) if mod is not None else entry.mod_id
    note = _tier_note(reader.tiers, [entry.mod_id]) if mod is not None else ""
    wanted = any(int(c) == 2 for c in entry.contribution)
    tier = tier_of(note)
    return {"side": "offer", "text": text, "tier": tier, "source": "veiled", "wanted": wanted, "any": False, "key": f"offer|{text}|{tier['tag']}|veiled"}


_ORD = {}


def ordinary_tiers(data, base_id: str, ilvl) -> dict:
    """The ordinary mods the base rolls (its first matching spawn tag weighs > 0) at the item level: game text -> tier counted from the top
    of its mod type (1 = the best one the item level allows). Cached per base; `ilvl` None reuses the last one for the base."""
    if ilvl is None:
        return next((v for (b, _), v in _ORD.items() if b == base_id), {})
    if (base_id, ilvl) in _ORD:
        return _ORD[(base_id, ilvl)]
    base = data.base_items[base_id]
    tags = set(base.tags)
    by_type = defaultdict(list)
    for mod in data.mods.values():
        if mod.domain != base.domain or mod.generation_type not in ("prefix", "suffix") or mod.required_level > ilvl:
            continue
        w = next((x.weight for x in mod.spawn_weights if x.tag in tags), 0)
        if w > 0:
            by_type[mod.type].append(mod)
    out = {}
    for mods in by_type.values():
        for k, mod in enumerate(sorted(mods, key=lambda x: -x.required_level), 1):
            out.setdefault(mod_text(mod), k)
    _ORD[(base_id, ilvl)] = out
    return out


def essence_row(data, reader, name: str, base_id: str) -> dict | None:
    """The row the essence `name` forces on the base (its game text, side and tier note); None when it forces nothing there."""
    ess = next((e for e in data.essences.values() if e.name == name), None)
    mod_id = None if ess is None else forced_mod_id(data, ess, base_id)
    mod = None if mod_id is None else data.mods.get(mod_id)
    if mod is None or mod.generation_type not in ("prefix", "suffix"):
        return None
    text = mod_text(mod)
    tier = tier_of(_tier_note(reader.tiers, [mod_id]))
    ordn = ordinary_tiers(data, base_id, None)
    if tier["tag"] == "essence" and text in ordn:
        tier = dict(tier, tag=f"T{ordn[text]}")
    return {"side": mod.generation_type, "text": text, "tier": tier, "source": "essence", "wanted": False, "any": False,
            "key": "|".join((mod.generation_type, text, tier["tag"], "essence"))}


def merged_rows(per: list[dict], cap, ab) -> dict:
    """The card of states that differ only in what their (reroll) action erases: the rows all of them hold, then `any mod` for the slots all
    of them fill otherwise, `any mod or empty` for the spread, `empty` for the rest."""
    out = dict(per[0])
    for side in ("prefix", "suffix"):
        named = [Counter(x["key"] for x in r[side] if not x["any"]) for r in per]
        shared = named[0]
        for c in named[1:]:
            shared = shared & c
        keep = []
        left = Counter(shared)
        for x in per[0][side]:
            if not x["any"] and left[x["key"]] > 0:
                keep.append(x)
                left[x["key"]] -= 1
        # a slot drawn "any mod or empty" (the bought item's free slot) counts as empty for the least and filled for the most
        fmin = [sum(1 for x in r[side] if x["text"] not in ("empty", "any mod or empty")) - len(keep) for r in per]
        fmax = [sum(1 for x in r[side] if x["text"] != "empty") - len(keep) for r in per]
        limit = len(per[0][side])
        anyrow = {"side": side, "text": "any mod", "tier": {"tag": "", "roll_min": None, "essence": None}, "source": None, "wanted": False, "any": True, "key": f"{side}|any mod||"}
        orrow = dict(anyrow, text="any mod or empty", key=f"{side}|any mod or empty||")
        emp = dict(anyrow, text="empty", key=f"{side}|empty||")
        rows = keep + [anyrow] * min(fmin) + [orrow] * (max(fmax) - min(fmin))
        rows += [emp] * max(0, limit - len(rows))
        out[side] = rows[:max(limit, len(keep))]
    offers = {tuple(x["key"] for x in r["offer"]) for r in per}
    out["offer"] = per[0]["offer"] if len(offers) == 1 else []
    return out


def decides(x: dict) -> bool:
    """A row that tells items apart for the route: a wanted mod at its tier, a fractured, crafted or veiled one. An unwanted mod or a wanted
    family below its tier does not by itself: two items differing only there are one when the next action treats them alike."""
    if x["any"] and x["source"] != "fractured":
        return False
    # a wanted mod's group below its tier decides too (A, dispatcher 2026-11-25: it blocks the tier; drawn as itself "[ниже тира]", never
    # as "рандомный")
    return x["source"] in ("fractured", "crafted", "metamod", "veiled") or bool(x["wanted"])


ANY = {"tier": {"tag": "", "roll_min": None, "essence": None}, "source": None, "wanted": False, "any": True, "text": "any mod"}


def hidden_as_any(r: dict, hide: Counter) -> dict:
    """The rows of a landing with the named rows its source card hid (`hide`, by key) still hidden: what the card did not name before the
    action, an outcome does not name after it (it only says what the action did)."""
    if not hide:
        return r
    left = Counter(hide)
    out = dict(r)
    for side in ("prefix", "suffix"):
        rows = []
        for x in r[side]:
            if left[x["key"]] > 0:
                left[x["key"]] -= 1
                rows.append(dict(ANY, side=side, key=f"{side}|any mod||"))
            else:
                rows.append(x)
        out[side] = rows
    return out


def anon(r: dict, card: dict, with_hidden: bool = False, keep: Counter | None = None):
    """The rows of one real item as the card `card` draws it: a named row the card does not show (it stands for several items) is "any mod"
    (but the rows in `keep`: what the item already held before the action, which the action did not change)."""
    hidden = Counter()
    out = dict(r)
    for side in ("prefix", "suffix"):
        shown = Counter(x["key"] for x in card[side] if not x["any"] or x["source"] == "fractured") + Counter({k: v for k, v in (keep or {}).items() if k.startswith(side + "|")})
        rows = []
        for x in r[side]:
            if (not x["any"] or x["source"] == "fractured") and shown[x["key"]] > 0:
                shown[x["key"]] -= 1
                rows.append(x)
            elif x["any"] or x["text"] == "empty":
                rows.append(x)
            else:
                hidden[x["key"]] += 1
                rows.append(dict(ANY, side=side, key=f"{side}|any mod||"))
        out[side] = rows
    return (out, hidden) if with_hidden else out


def cls_lost(o, on_r) -> bool:
    """A wanted row the item held at its tier is gone (a remove, a downgrade, a rebuy, or a reroll that did not keep it)."""
    held = {x["key"] for x in on_r["prefix"] + on_r["suffix"] if x["wanted"] and x["tier"]["tag"] != "below" and not x["any"]}
    if not held:
        return False
    for c in o["change"]:
        if c["op"] in ("remove", "downgrade") and c["row"] and c["row"]["key"] in held:
            return True
        if c["op"] == "rebuy":
            return True
        if c["op"] == "reroll" and not held <= {x["key"] for x in c["keeps"]}:
            return True
    return False


def junk_count(r: dict, side: str):
    """(unwanted mods on the side, definite?) of a card: definite unless it has an "any mod or empty" row."""
    n = sum(1 for x in r[side] if x["text"] == "any mod")
    return n, not any(x["text"] == "any mod or empty" for x in r[side])


def row_diff(a: dict, b: dict) -> list[dict]:
    """What changed from card a to card b, as ops: rarity, unveil/pick (offer), imprint, then the named rows gone and come (a wanted family
    that only changed its tier is an up/downgrade, a row that became fractured a fracture), then the unwanted mods per side when both cards
    say how many there are."""
    ops = []
    if a["rarity"] != b["rarity"]:
        ops.append(op("rarity", value=b["rarity"]))
    if b["imprints"] > a["imprints"] or (b["imprints"] and b.get("imprint_of") != a.get("imprint_of") and b["imprints"] == a["imprints"]):
        ops.append(op("imprint"))
    named = lambda r: [x for s in ("prefix", "suffix") for x in r[s] if not x["any"] or x["source"] == "fractured"]
    ak = Counter(x["key"] for x in named(a))
    bk = Counter(x["key"] for x in named(b))
    rows = {x["key"]: x for r in (a, b) for x in named(r)}
    gone = list((ak - bk).elements())
    come = list((bk - ak).elements())
    if a["offer"] and not b["offer"]:
        veil = [k for k in gone if rows[k]["source"] == "veiled"]
        picked = [k for k in come if rows[k]["source"] != "veiled"]
        if veil and picked:
            ops.append(op("pick", row=rows[picked[0]]))
            gone.remove(veil[0]); come.remove(picked[0])
    if b["offer"] and not a["offer"]:
        ops.append(op("unveil", got=b["offer"]))
    fam = lambda x: (x["side"], re.sub(r"\(?-?[\d.]+(?:-[\d.]+)?\)?|#", "#", x["text"]))
    for k in list(gone):
        x = rows[k]
        for k2 in list(come):
            y = rows[k2]
            if k not in gone or k2 not in come or fam(x) != fam(y):
                continue
            if y["source"] == "fractured" and x["source"] != "fractured":
                ops.append(op("fracture", row=y))
            elif x["tier"]["tag"] == "below" and y["tier"]["tag"] != "below":
                # the asked tier rolled short and rolled again to the asked value (a Divine Orb): the value rose, not the tier (2026-11-30)
                ops.append(op("upgrade_roll" if x["text"] == y["text"] and x["tier"].get("rolled_words") else "upgrade", row=y))
            elif y["tier"]["tag"] == "below" and x["tier"]["tag"] != "below":
                ops.append(op("downgrade", row=y))
            else:
                continue
            gone.remove(k); come.remove(k2)
            break
    for k in list(gone):  # an unwanted mod that became fractured: the junk row on one side, a fractured junk row on the other
        x = rows[k]
        if not x["any"] or x["source"] == "fractured":
            continue
        for k2 in list(come):
            y = rows[k2]
            if y["any"] and y["source"] == "fractured" and y["side"] == x["side"] and k in gone:
                ops.append(op("fracture", row=y)); gone.remove(k); come.remove(k2)
                break
    # O: a below-tier wanted mod drawn as itself on one card and as "рандомный" on the other (the cards draw it by their own need) is the
    # same mod: no change (else an Annulment reads "сняло 2, добавило 1", I5)
    shift = {"prefix": 0, "suffix": 0}
    _absorbed = []
    for side in ("prefix", "suffix"):
        na, _ = junk_count(a, side)
        nb, _ = junk_count(b, side)
        for k in [k for k in list(gone) if rows[k]["side"] == side and rows[k].get("wanted") and rows[k]["tier"]["tag"] == "below"]:
            if nb - na - shift[side] > 0:
                gone.remove(k); shift[side] += 1
        # ... unless the random mods it came from are known and none is of its family (a Harvest swap turned a Cold into a Fire
        # Resistance: a real change, 2026-11-30, w0126-quiver I4)
        fams_a = [x.get("family") for x in a[side] if x["any"] and x["source"] != "fractured"]
        for k in [k for k in list(come) if rows[k]["side"] == side and rows[k].get("wanted") and rows[k]["tier"]["tag"] == "below"]:
            if fams_a and all(f for f in fams_a) and not any(short_text(f) == short_text(rows[k]["text"]) for f in fams_a):
                continue
            if na - nb + shift[side] > 0:
                come.remove(k); shift[side] -= 1
                _absorbed.append(k)
    for k, n in Counter(gone).items():
        ops.append(op("remove", row=rows[k], count=n))
    for k, n in Counter(come).items():
        ops.append(op("add", row=rows[k], count=n))
    for side in ("prefix", "suffix"):
        na, da = junk_count(a, side)
        nb, db = junk_count(b, side)
        nb -= shift[side]
        if da and db and na != nb:
            row = {"side": side, "text": "any mod", "tier": {"tag": "", "roll_min": None, "essence": None}, "source": None, "wanted": False, "any": True, "key": f"{side}|any mod||"}
            ops.append(op("add" if nb > na else "remove", row=row, count=abs(nb - na)))
    if not ops and _absorbed:  # the cards differ by that row alone: it is the change (a random mod turned into it: I4, w0126-quiver)
        for k in _absorbed:
            sd = rows[k]["side"]
            ops.append(op("remove", row={"side": sd, "text": "any mod", "tier": {"tag": "", "roll_min": None, "essence": None}, "source": None, "wanted": False, "any": True, "key": f"{sd}|any mod||"}))
            ops.append(op("add", row=rows[k]))
    # no action adds a fractured mod: a fractured row that appears is a mod of the item that became fractured (the unwanted mod it was,
    # if one is said to go, is that mod)
    for o_ in [o_ for o_ in ops if o_["op"] == "add" and o_["row"] and o_["row"]["source"] == "fractured"]:
        o_["op"] = "fracture"
        rm = next((x for x in ops if x["op"] == "remove" and x["row"] and x["row"]["any"] and x["row"]["side"] == o_["row"]["side"]), None)
        if rm:
            rm["count"] -= 1
            if rm["count"] <= 0:
                ops.remove(rm)
    return ops


def op(name, row=None, count=1, value=None, got=None, keeps=None, always=None):
    return {"op": name, "row": row, "keeps": keeps or [], "always": always or [], "got": got or [], "count": count, "value": value}


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return ""

