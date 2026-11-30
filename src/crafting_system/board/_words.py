"""The words of the board, made once by the model from vocab.ru.json and the game's texts (the renderer and the dump print them as they are).

General rules only: a row's short name is its game text without its figures; every other word is a vocabulary entry."""

import json
import re
from pathlib import Path

V = json.loads((Path(__file__).resolve().parent / "vocab.ru.json").read_text(encoding="utf-8"))
# only a range or "#" is a roll; a fixed figure ("+1 to Level of all Skill Gems", "Pierce 2 additional Targets") is part of the mod
BELOW_MARK = ""  # stage boards: "↓" for "ниже тира" in rows
SHORT_NAMES: dict = {}  # short(text) -> the board's shorter name (set by stages.py; the legend defines each)
_FIG = re.compile(r"[+-]?\(\s*-?[\d.]+\s*-\s*-?[\d.]+\s*\)%?|[+-]?#%?")


def short(text: str) -> str:
    """The game text of a mod without its figures: "+(130-144) to maximum Life" -> "maximum Life", "(68-100)% increased Evasion Rating"
    -> "increased Evasion Rating"; a hybrid keeps both lines ("maximum Life / Mana Regeneration")."""
    parts = []
    for line in text.split(" / "):
        t = _FIG.sub("", line)
        t = re.sub(r"\s+", " ", t).strip()
        t = re.sub(r"^to ", "", t)
        t = re.sub(r"^(?:seconds?|metres?) ", "", t)
        parts.append(t)  # the game's own case: the name is a piece of the card's text (agent 8, C5: "Increased Energy Shield" vs "increased")
    return " / ".join(p for p in parts if p)


def tier_word(t: dict) -> str:
    tag = t.get("tag") or ""
    if tag == "below" and BELOW_MARK:  # a stage board's rows: the card's own mark (its legend defines it)
        return BELOW_MARK
    if tag == "below":  # a wanted family below the asked roll (it may be the asked tier with a low roll): said by the value
        return (V["tier"]["below_roll"] + (f" ({V['tier']['rolled']} {t['rolled_words'].replace(' or ', ' или ').replace(' to ', '–')})" if t.get("rolled_words") else "")) if t.get("roll_min") else V["tier"]["below"]
    if tag == "any" or tag == "essence" or not tag:
        return ""
    if t.get("roll_min"):  # the value the target asks for is said with the tier, every time the row is named
        return f"{tag} ({V['tier']['roll_min']} {'/'.join(map(str, t['roll_min']))})"
    return tag


def row_name(r: dict) -> str:
    """A row named in words: its short name and tier ("maximum Life T1"); an unwanted row by its side; a fractured or crafted one marked."""
    if r["any"]:
        word = V["any_row"][r["side"]] if r["side"] in ("prefix", "suffix") else V["any_row"]["one"]
        if r.get("tag"):
            word += f" ({V['junk_tag'][r['tag']]})"
        return word + (f" ({V['source']['fractured']})" if r.get("source") == "fractured" else "")
    src0 = r.get("source")
    name = r["text"] if src0 == "metamod" else short(r["text"])  # a metamod's figure is its meaning ("up to 3 Crafted Modifiers")
    name = SHORT_NAMES.get(name, name)  # a board's shorter names (stage boards, rule A); empty on the flat boards
    if name.startswith("one of "):  # a target's "one of" row, in the board's words (R04 reader: "one of to Fire Resistance")
        name = V["summary"]["one_of"] + " " + re.sub(r"^to ", "", name[len("one of "):]).replace(" / to ", " / ")
    tw = tier_word(r["tier"])
    src = r.get("source")
    out = name + (f" {tw}" if tw else "")
    if src in ("fractured", "crafted", "metamod", "veiled"):
        out += f" ({V['source'][src]})"
    return out


def count_word(n: int, side: str) -> str:
    if side not in ("prefix", "suffix"):
        return V["any_row"]["one"]
    return V["any_row"][side] if n == 1 else f"{n} {V['any_row'][side + '_many']}"


def change_words(c: dict) -> str:
    op = c["op"]
    if op == "reroll":
        keeps = ", ".join(row_name(r) for r in c["keeps"])
        # what it rolled that the target wants: the rows of this landing first, then what the action always gives (an essence's mod);
        # what it keeps is said once, in the step's window
        # what the action always gives is said once in the step's window ("всегда даёт"), never again in its rows (only what differs)
        always = {row_name(r) for r in c.get("always", [])}
        got = list(dict.fromkeys(n for n in [row_name(r) for r in c["got"]] if n and n not in always))
        head = (V["op"]["reroll"] + " " + keeps) if keeps else V["op"]["reroll_all"]
        tail = V["op"]["reroll_got"] + " " + ", ".join(got) if got else V["op"]["reroll_none"]
        # what the action always gives that the target wants (an essence's mod) or a player sees (a veiled mod) did land: never "ничего
        # нужного не выпало" then; named first, then what else came (dispatcher 2026-11-28; R13, R06, R24 readers)
        forced = list(dict.fromkeys(row_name(r) for r in c.get("always", []) if r.get("wanted") or r.get("source") == "veiled"))
        if forced and not got:  # the step's title says what it always gives; a row that rolled nothing else says so, naming it once
            veiled = [r for r in c.get("always", []) if r.get("source") == "veiled"]
            tail = (V["op"]["reroll_veiled_none"][veiled[0]["side"]] if veiled and len(forced) == 1
                    else V["op"]["reroll_forced_none"].replace("{mods}", ", ".join(forced)))
        junk = [count_word(n, side) for side, n in (c.get("junk") or {}).items() if n]
        lr = c.get("like_rows") or {}  # R04 root reader 8: the landing card's random rows of a side, said as it draws them
        junk += [count_word(n, side) + " " + V["any_row"]["or_empty"] for side, n in (c.get("junk_or") or {}).items() if n and side not in lr]  # I: open slots of the card
        junk += [lr[side] if side in lr else V["any_row"]["like_card_" + side + "_self"] if n == "self" else V["any_row"]["like_card_" + side].replace("{n}", str(n)) for side, n in (c.get("like_card") or {}).items() if n]
        junk += [V["op"]["no_junk_" + side] for side in c.get("junk_zero") or []]  # a side other rows of the step count, empty here
        if junk:
            tail += ", " + ", ".join(junk)
        # a veiled mod is seen on the item: said when the landing holds more or fewer than the action always gives (H61, agent 8)
        alw = {sd: sum(1 for r in c.get("always", []) if r.get("source") == "veiled" and r["side"] == sd) for sd in ("prefix", "suffix")}
        for sd, n in (c.get("veiled") or {}).items():
            if n > alw.get(sd, 0):
                tail += ", " + V["op"]["veiled_yes"][sd]
            elif n < alw.get(sd, 0):
                tail += ", " + V["op"]["veiled_no"][sd]
        return tail if not keeps else f"{tail}"
    if op in ("add", "remove", "upgrade", "upgrade_roll", "downgrade", "fracture", "pick"):
        r = c["row"]
        n = c.get("count", 1)
        if r["any"] and op in ("add", "remove"):
            return f"{V['op'][op]} {count_word(n, r['side'])}" + (f" ({V['junk_tag'][r['tag']]})" if r.get("tag") else "") + (f" ({V['source']['fractured']})" if r.get("source") == "fractured" else "")
        return f"{V['op'][op]} {row_name(r)}" + (f" ×{n}" if n > 1 else "")
    if op == "reveal":  # S: the unwanted mod that tells this item from a drawn card's look-alike, named
        return ", ".join(V["op"]["reveal"].replace("{rnd}", V["any_row"][r["side"]]).replace("{mod}", short(r["family"])) for r in c["rows"])
    if op == "rarity":
        return f"{V['op']['rarity']} {V['rarity'].get(c['value'], c['value'])}"
    if op == "unveil":
        return V["op"]["unveil"] + ": " + "; ".join(row_name(dict(r, source=None)) for r in c["got"])
    if op == "buy":
        return V["op"]["buy"]
    if op == "finish":  # a finish step's end: what the finished item gains (a catalyst quality, a base implicit's roll), game text
        return f"{V['op']['finish']} {c['value']}"
    if op in V["op"]:
        return V["op"][op]
    return "?" + op


def outcome_words(o: dict) -> str:
    if not o["change"]:
        return V["dest"]["again"] if o["class"] == "again" else V["op"]["got_all"] if o["class"] == "goal" else ""
    return ", ".join(w for w in (change_words(c) for c in o["change"]) if w)


def step_name(s: dict) -> str:
    """C2 (dispatcher 2026-11-25): the craft's name alone, as the game names it (the summary card's rows): the step title without what it
    explains (an essence's "always" mod, a finish's "until")"""
    a = s["action"]
    if a["kind"] == "finish":
        return a["game_name"]
    return step_title(dict(s, always=None))


def step_title(s: dict) -> str:
    a = s["action"]
    if a["kind"] == "finish":  # a finish step (#1234): "<Intrinsic Catalyst>, пока не будет <Intrinsic catalyst quality 20% or more>"
        return f"{a['game_name']}, {a['until']}" if a.get("until_ru") else f"{a['game_name']}{V['op']['finish_until']} {a['until']}"
    if a["kind"] == "open" and a["game_name"]:  # an orb used on the bought Normal base: the orb's own name
        name = a["game_name"]
    elif a["kind"] in V["action"]:
        name = V["action"][a["kind"]] + (f" ({a['game_name']})" if a["game_name"] else "")
    else:
        name = a["game_name"]
    if a.get("adds"):  # a bench craft is named with its figures, as the bench lists it (2026-11-30, R11 reader: "Strength" with no value)
        ad = a["adds"]
        name += ": " + (row_name(dict(ad, text=ad["text"], source="metamod")).replace(f" ({V['source']['metamod']})", f" ({V['source']['crafted']})") if ad.get("source") == "crafted" and not ad.get("any") else row_name(ad))
    elif s.get("always"):  # what the action always gives (an essence's mod) is named on the step itself, every time it is used
        # a reroll that keeps mods other than the fractured ones (a lock, a metamod) does not reroll "the item": it says what it keeps
        alw_ = {row_name(r) for r in s["always"]}
        kept = [r for r in s.get("keeps") or [] if r.get("source") != "fractured" and row_name(r) not in alw_]  # what it gives back is no keep
        word = V["op"]["always_kept"].replace("{kept}", ", ".join(row_name(r) for r in kept)) if kept else V["op"]["always"]
        name += ": " + word + " " + ", ".join(row_name(r) + (" " + V["op"]["always_junk_" + r.get("side", "suffix")] if not r.get("wanted") and r.get("source") != "veiled" and V["op"].get("always_junk_" + r.get("side", "suffix")) else "") for r in s["always"])
    return name


_CAT = re.compile(r"^(\w+) catalyst quality (\d+)% or (more|less)$")
_CAT2 = re.compile(r"^Quality \([^)]*\) (\d+)% or (more|less) \((\w+) Catalyst\)$")  # the page's form since main 30520dd9 (_route_card._quality)


def req_words(text: str, kind: str, until: bool = False) -> str:
    """G1 (agent 9): a finish requirement in Russian frame words around its game parts (the catalyst's name, the threshold, the implicit's
    text): "качество от Intrinsic Catalyst 20% или больше", "имплицит +35 to Strength"; until=True gives the step title's "пока ..." form.
    Parts joined by "; " are said one by one; a part no rule knows stays as it is (check.py G1 finds it)."""
    out = []
    for part in text.split("; "):
        m = _CAT.match(part)
        m2 = None if m else _CAT2.match(part)
        if m2:
            m = (part, m2[3], m2[1], m2[2])
        if m:
            out.append(V["op"]["req_catalyst_until" if until else "req_catalyst"].format(name=m[1] + " Catalyst", n=m[2], cmp=V["op"]["req_" + m[3]]))
        elif kind == "implicit":
            out.append(V["op"]["req_implicit_until" if until else "req_implicit"].format(t=part))
        else:
            out.append(part)
    return "; ".join(out)


def step_notes(s: dict) -> list:
    """What a reroll step always gives and what it keeps, said once (the step's window), never in its outcome rows."""
    out = []
    if s.get("keeps"):
        out.append(f"{V['op']['keeps']}: " + ", ".join(row_name(r) for r in s["keeps"]))
    bl = s.get("blocks")
    if bl:  # a bench craft the plan removes later without the goal wanting it: the natural mods of its family it keeps out (#1629)
        line = V["block"]["head"] + (": " + ", ".join(dict.fromkeys(re.sub(r"\(?-?[\d.]+(?:-[\d.]+)?\)?", "#", t) for t in bl["family"])) if bl["family"] else "")
        if bl.get("wanted"):
            nx = bl["next"]
            act = nx["game_name"] or V["action"].get(nx["kind"], nx["kind"])
            line += (f" — {V['block']['next']} {act} {V['block']['gives']} {row_name(bl['wanted'])} {V['block']['in']} {_pct(bl['with'])}"
                     f" {V['block']['instead']} {_pct(bl['without'])}")
        out.append(line)
    return out


def block_figures(bl: dict) -> str:
    """"следующий Exalted Orb даёт X в p% вместо q%" of a bench craft's block (empty where the plan weighed no next action)"""
    if not bl.get("wanted"):
        return ""
    nx = bl["next"]
    act = nx["game_name"] or V["action"].get(nx["kind"], nx["kind"])
    return f"{V['block']['next']} {act} {V['block']['gives']} {row_name(bl['wanted'])} {V['block']['in']} {_pct(bl['with'])} {V['block']['instead']} {_pct(bl['without'])}"


def _pct(p: float) -> str:
    return (f"{p * 100:.1f}" if p * 100 >= 1 else f"{p * 100:.2f}").replace(".", ",") + "%"


def key_names(key: str) -> str:
    """An imprint's contents (row keys "side|text|tier|source + ...") as short row names."""
    out = []
    for k in key.split(" + "):
        side, text, tier, src = (k.split("|") + ["", "", "", ""])[:4]
        if side == "rarity":  # an imprint is the item it restores (model/merge.imprint_key): its rarity first
            out.append(V["imprint_rarity"].get(text, text))
            continue
        out.append(row_name({"any": text.startswith("any mod"), "side": side, "text": text, "tier": {"tag": tier}, "source": src or None}))
    return " + ".join(out)


def jump_label(words: str, it: dict) -> str:
    """The name a jump "→ N" adds after its number: the card's label, unless the row's own words already name all of it."""
    # every row already says what the step did to the card above it, and the number is a link to the card: a name after it only
    # repeats rows the reader just read (fault e), so no jump carries a name
    lab = ""
    if not lab:
        return ""
    names = [x.strip(" …") for x in lab.split(" + ")]
    return "" if all(nm and nm in words for nm in names) else lab


def item_label(it: dict) -> str:
    """A short label for a jump to an item: the rows that tell it apart for the route (wanted at tier, fractured, crafted), by short name."""
    names = [row_name(r) for r in it["prefixes"] + it["suffixes"] if not r["any"] and r["tier"]["tag"] != "below" and (r["wanted"] or r["source"] in ("crafted", "metamod", "veiled"))]
    return " + ".join(names[:3]) + (" …" if len(names) > 3 else "")


def alt_words(texts: list, rest: bool = False, full: bool = False) -> str:
    """Several things one action did (likeliest first), as one row: "A или B или C". More than three: the two likeliest, then, when the row
    is its step's only such row, "или любой другой исход, кроме строк выше" (rest), else "или ещё N исходов (список — по клику на шаг)";
    the step window lists them all (alt_list). Never "или другое" (agent 7, NOTES 10)."""
    t = [x for x in dict.fromkeys(texts) if x]
    head = t[0].split(" ")[0] if t else ""
    if head and not any(", " in x for x in t) and all(x.split(" ")[0] == head and " " in x for x in t):  # one verb said once: "добавило A или B"
        t = [t[0]] + [x[len(head) + 1:] for x in t[1:]]
    more = 0
    if len(t) > 3 and not full:  # full: every landing named (a step window's line, where there is no further click)
        more, t = len(t) - 2, t[:2]
    # R7 (proof round 2): what every landing shares at its start is said once, then only what differs ("выпало A, B, рандомный суффикс;
    # или рандомный префикс, рандомный суффикс"); a landing that adds nothing to the shared part reads "больше ничего"
    parts = [x.split(", ") for x in t]
    k = 0
    while len(t) > 1 and all(len(p_) > k for p_ in parts) and len({p_[k] for p_ in parts}) == 1:
        k += 1
    if k:
        head_s = ", ".join(parts[0][:k])
        t = [head_s + ", " + ", ".join(parts[0][k:]) if len(parts[0]) > k else head_s] + [", ".join(p_[k:]) or V["op"]["nothing_more"] for p_ in parts[1:]]
        if len(parts[0]) == k:
            t[0] = head_s + ", " + V["op"]["nothing_more"]
    # a landing that did several things keeps its commas; the landings are then told apart by "; или"
    sep = f"; {V['op']['or']} " if any(", " in x for x in t) else f" {V['op']['or']} "
    if more and rest:
        return sep.join(t) + sep + V["fold"]["or_rest"].replace(V["op"]["or"] + " ", "", 1) + " " + V["fold"]["click"]
    if more:
        form = V["fold"]["or_more"][_pl(more)]
        return sep.join(t) + sep + form.replace("{n}", str(more)).replace(V["op"]["or"] + " ", "", 1) + " " + V["fold"]["click"]
    return sep.join(t)


def _pl(n: int) -> int:
    return 0 if n % 10 == 1 and n % 100 != 11 else 1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2


ALT_MAX = 15  # the step window lists at most this many landings of one row, then one line for the rest (how many, how likely together)


def alt_list(pairs: list) -> list | None:
    """The list behind a row that alt_words cut: [{chance, words}] likeliest first, equal words summed, at most ALT_MAX and then
    "ещё N исходов, каждый реже p" with their summed chance; None when the row was not cut (three or fewer)."""
    acc = {}
    for p, w in pairs:
        if w:
            acc[w] = acc.get(w, 0.0) + p
    if len(acc) <= 3:
        return None
    srt = sorted(acc.items(), key=lambda kv: -kv[1])
    out = [{"chance": p, "words": w} for w, p in srt[:ALT_MAX]]
    tail = srt[ALT_MAX:]
    if tail:
        n = len(tail)
        out.append({"chance": sum(p for _, p in tail), "words": V["fold"]["alt_tail"][_pl(n)].replace("{n}", str(n)).replace("{p}", _pct(srt[ALT_MAX - 1][1])), "tail": n})
    return out
