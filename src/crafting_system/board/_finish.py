"""The board's last pass, on the JSON only: the buy as a step with no card, the words of every row and step, one row per destination of a
step (a return to a reroll item said once), equal words told apart by the destination's difference, at most K_ROWS rows per step (the rest
in the step's "прочее"), the returns into each item, the layout. General rules only."""

import json
import re
from collections import Counter, defaultdict

from . import _words as W

BRANCH_VISITS = 0.05  # a branch column needs at least this many arrivals at its head per craft
MAX_BRANCH_COLUMNS = 4  # columns besides the spine (one of them the side column), so the board stays within 3 screens for any craft
MAX_COLUMNS = 6  # columns in all (spine included): at about 650 px each, 3 screens wide
FOLD_ROW = 0.05  # K (dispatcher 2026-11-25): a row this likely per use is no rare outcome: never folded by the row cap (build.FOLD_ROW)
K_ROWS = 6  # at most this many outcome rows per step besides "again" and "прочее"
ORDER = {"goal": 0, "next": 1, "back": 2, "worse": 2, "rebuy": 3, "again": 4}


def _renumber(board):
    """The buy is a step, not a card: it has no item above it (`on` null, id "buy", n 0); the items are numbered from 1, the start first."""
    items = board["items"]
    buy = items[0]
    assert buy["kind"] == "buy"
    rest = items[1:]
    newid = {buy["id"]: "buy"}
    for it in rest:
        it["n"] -= 1
        newid[it["id"]] = f"i{it['n']}"
    for it in rest:
        it["id"] = newid[it["id"]]
    for s in board["steps"]:
        s["on"] = None if s["on"] == buy["id"] else newid[s["on"]]
        s["id"] = "buy" if s["on"] is None else f"s{s['n'] - 1}"
        s["n"] = 0 if s["on"] is None else s["n"] - 1
        for o in s["outcomes"]:
            if o["to"] != "goal":
                o["to"] = newid[o["to"]]
        for f in ((s.get("folded") or {}).get("rows") or []):
            if f.get("to") and f["to"] != "goal":
                f["to"] = newid[f["to"]]
            if f.get("exits"):  # where it comes back to the board: the buy item is a rebuy
                ex = {}
                for k, q in f["exits"].items():
                    k2 = "rebuy" if k == buy["id"] else newid.get(k, k)
                    ex[k2] = ex.get(k2, 0.0) + q
                f["exits"] = ex
    board["items"] = rest
    board["steps"].sort(key=lambda s: s["n"])
    board["buy"] = {"base": buy["base"], "rarity": buy["rarity"], "item_level": buy["item_level"], "price_each_chaos": next(s for s in board["steps"] if s["on"] is None)["action"]["price_each_chaos"]}
    lay = board["layout"]
    lay["spine"] = [newid_step(x) for x in lay["spine"]]
    return newid


def newid_step(sid):
    n = int(sid[1:])
    return "buy" if n == 1 else f"s{n - 1}"


def _merge_rows(s, items):
    """Rows of one step that reach one item with one class are one row; into a reroll item (whose card says only what it keeps) the words
    are the wanted rows the item lost there, else "снова под перекат"."""
    # M (dispatcher 2026-11-25): a row says only what its landing card's drawing tells apart: where the card draws a side's unwanted mods
    # "… или пусто", the row counts only the ones the card draws for sure on that side
    for o in s["outcomes"]:
        d = items.get(o["to"])
        if d is None:
            continue
        for c in o["change"]:
            if c.get("op") == "reroll" and c.get("junk"):
                for sd in ("prefix", "suffix"):
                    if any(r["text"] == "any mod or empty" for r in d[sd + "es"]):
                        c["junk"] = dict(c["junk"], **{sd: sum(1 for r in d[sd + "es"] if r["text"] == "any mod" and r.get("source") != "fractured")})
    groups = defaultdict(list)
    for o in s["outcomes"]:
        groups[(o["to"], o["class"])].append(o)
    out = []
    for (to, cls), os_ in groups.items():
        if len(os_) == 1:
            out.append(os_[0])
            continue
        o = dict(max(os_, key=lambda x: x["chance"]))
        o["chance"] = sum(x["chance"] for x in os_)
        o["views"] = _union_views(os_)
        o["lost"] = any(x["lost"] for x in os_)
        texts = {W.outcome_words(x) for x in os_}
        if len(texts) > 1 and to in items and items[to]["kind"] != "reroll" and cls not in ("rebuy", "again"):
            out.extend(os_)  # an exact card: rows that did different things stay rows of their own
            continue
        if len(texts) > 1:
            # rows that did the same thing to different unwanted mods: one row, "<op> an unwanted mod"
            shapes = {tuple((c["op"], bool(c["row"] and not c["row"]["wanted"])) for c in x["change"] if c["op"] != "rebuy") for x in os_}
            if len(shapes) == 1 and all(a_ for (_, a_) in next(iter(shapes))) and next(iter(shapes)):
                o["change"] = [dict(c, row=dict(c["row"], side="any", any=True, source=None if c["op"] == "fracture" else c["row"]["source"]), count=1) if c["row"] else c for c in os_[0]["change"]]
                out.append(o)
                continue
            lost = None
            for x in os_:
                gone = {c["row"]["key"] for c in x["change"] if c["op"] in ("remove", "downgrade") and c["row"] and not c["row"]["any"]}
                lost = gone if lost is None else lost & gone
            rows = [c["row"] for c in os_[0]["change"] if c["op"] in ("remove", "downgrade") and c["row"] and c["row"]["key"] in (lost or set())]
            o["change"] = [{"op": "remove", "row": r, "keeps": [], "always": [], "got": [], "count": 1, "value": None} for r in rows]
            o["merged"] = True
            o["alt_changes"] = [x["change"] for x in sorted(os_, key=lambda x: -x["chance"])]  # what each merged landing did (Y1's reason)
            # the row says what the action did, in game words (the likeliest landings first), never only that the item goes back
            srt = sorted(os_, key=lambda x: -x["chance"])
            acc = defaultdict(float)
            for x in srt:
                acc[W.outcome_words(x)] += x["chance"]
            o["alt_texts"] = [w for w, _ in sorted(acc.items(), key=lambda kv: -kv[1])]
            o["alt_words"] = W.alt_words(o["alt_texts"])
            def _loses(x):  # LOOP: a landing the next reroll of this same card erases holds a wanted mod the card does not draw
                if cls != "again" or to not in items or s["action"]["kind"] not in REROLL_K:
                    return ""
                drawn_ = {r["key"] for r in items[to]["prefixes"] + items[to]["suffixes"]}
                got_ = [g for c in x.get("change") or [] if c.get("op") == "reroll" for g in c.get("got") or [] if g["key"] not in drawn_
                        and (g.get("tier") or {}).get("tag") != "below"]
                return (", " + W.V["op"]["again_loses"]) if got_ else ""
            o["alt_list"] = W.alt_list([(x["chance"], W.outcome_words(x) + _loses(x)) for x in srt])
        out.append(o)
    s["outcomes"] = out


def _card_diff(a, b):
    """What card b holds that card a lacks, in short words (named rows, unwanted mods and free slots per side)."""
    parts = []
    na = Counter(W.row_name(r) for r in a["prefixes"] + a["suffixes"] if not r["any"])
    nb = Counter(W.row_name(r) for r in b["prefixes"] + b["suffixes"] if not r["any"])
    parts += [n for n in (nb - na).elements()]
    for side, key in (("prefix", "prefixes"), ("suffix", "suffixes")):
        if any(r["text"] == "any mod or empty" for r in a[key] + b[key]):
            continue  # a card that does not know its unwanted mods on this side cannot be told apart by them
        ja = sum(1 for r in a[key] if r["text"] == "any mod" and r["source"] != "fractured")
        jb = sum(1 for r in b[key] if r["text"] == "any mod" and r["source"] != "fractured")
        ea = sum(1 for r in a[key] if r["text"] == "empty")
        eb = sum(1 for r in b[key] if r["text"] == "empty")
        # an unwanted mod's attack/caster tag tells two cards apart as much as their count does
        ta = Counter(W.row_name(r) for r in a[key] if r["text"] == "any mod" and r["source"] != "fractured")
        tb = Counter(W.row_name(r) for r in b[key] if r["text"] == "any mod" and r["source"] != "fractured")
        if jb != ja:
            parts.append(W.count_word(jb, side) if jb else W.V["op"]["no_junk_" + side])
        elif tb != ta:
            parts += list((tb - ta).elements())
        elif eb != ea:
            parts.append(f"{W.V['any_row']['free_' + side]}: {eb}")
    return ", ".join(parts)


def _count_caption(b, others, concrete=False):
    """A card among siblings of one step's equal words, in words that tell it from all of them: the named rows it holds that some sibling
    lacks, then each side's random count ("рандомный префикс, без рандомных суффиксов"), the attack/caster tags where a sibling differs."""
    nb = Counter(W.row_name(r) for r in b["prefixes"] + b["suffixes"] if not r["any"])
    parts = []
    for o in others:
        no = Counter(W.row_name(r) for r in o["prefixes"] + o["suffixes"] if not r["any"])
        parts += [n for n in (nb - no).elements() if n not in parts]
    for side, key in (("prefix", "prefixes"), ("suffix", "suffixes")):
        js = [r for r in b[key] if r["text"] == "any mod" and r["source"] != "fractured"]
        orr = sum(1 for r in b[key] if r["text"] == "any mod or empty")
        tags = sorted(W.row_name(r) for r in js if r.get("tag"))
        if concrete and js and not tags:
            # a folded row's own item (one concrete state): an untagged random mod there holds no tag; where a sibling's card draws the
            # tag on this side it is said "(не атака)" (attack-tag rule: R14 step 70, "сняло рандомный суффикс" twice)
            ot = {r["tag"] for o in others for r in o[key] if r["text"] == "any mod" and r.get("tag") and not r["tag"].startswith("not_")}
            if len(ot) == 1:
                tags = sorted(W.row_name(dict(r, tag="not_" + next(iter(ot)))) for r in js)
        if tags:  # a tag the card draws is said wherever the row speaks of that side (attack-tag rule, 14:00: one wording on card and row)
            parts += tags + ([W.count_word(len(js) - len(tags), side)] if len(js) > len(tags) else [])
        elif js or not orr:  # "без рандомных …" only where the side has no "или пусто" slot either (belt reader: it read as a contradiction)
            parts.append(W.count_word(len(js), side) if js else W.V["op"]["no_junk_" + side])
        if orr:
            parts.append(W.count_word(orr, side) + " " + W.V["any_row"]["or_empty"])
    return ", ".join(parts)


_MEAN = [0.0]
BIG_ROW = 0.20  # a row this likely per use is never folded by the row cap (readers: a 25% row in a lump is a hidden main way)
FOLD_NAME = 0.05  # a folded outcome this likely per use gets a line of its own (what happened, the next action, where it comes back)


def _plural(n, forms):
    """The Russian form for n: 1 исход, 2-4 исхода, 5+ исходов (11-14 take the third)."""
    return forms[0] if n % 10 == 1 and n % 100 != 11 else forms[1] if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else forms[2]


def _exit_mark(k, on, items, holds=()):
    """A place a folded outcome comes back to the board, as a row's mark: ✓, ✗ купить заново, → N, ↩ N заново."""
    if k == "goal":
        return W.V["class"]["goal"] + " " + W.V["dest"]["goal"]
    if k not in items:
        return W.V["class"]["rebuy"] + " " + W.V["dest"]["rebuy"]
    it = items[k]
    # Q (dispatcher 2026-11-25): a folded row is judged as a drawn one, against the step's card: ↩ iff that card holds a wanted mod at tier
    # and the card the row comes back to holds fewer
    h0 = _held(items.get(on))
    if (h0 > 0 and _held(it) < h0) or _earned(it) < _earned(items.get(on)):  # two marks: ↩ every made wanted mod lost, ↶ some kept
        return f"{W.V['class']['back' if _kept_earned(items.get(on), it) == 0 else 'back_part']} {it['n']}"
    g = "next"
    return f"{W.V['class'][g]} {it['n']}"


def _exits_words(ex, on, items, exact=False, holds=()):
    """Where a set of folded outcomes comes back to the board: the one place most of them reach, or the two likeliest. exact: every one
    of them lands right there (folded only by the row cap): said as the place itself, never "дальше обычно"."""
    tot = sum(ex.values())
    if tot <= 0:
        return ""
    top = sorted(ex.items(), key=lambda kv: -kv[1])
    def marks(ks):  # all of them up to four, else three and "и ещё N" (agent 8, C6: never "…")
        ms = list(dict.fromkeys(_exit_mark(k, on, items, holds) for k in ks))
        return ", ".join(ms) if len(ms) <= 4 else ", ".join(ms[:3]) + " " + W.V["fold"]["dest_more"].replace("{n}", str(len(ms) - 3)).replace("{w}", _plural(len(ms) - 3, W.V["fold"]["dest_more_forms"]))
    if exact or top[0][1] >= tot * (1 - 1e-9):  # one place takes them all: said as the place itself, never "обычно"
        return marks([k for k, _ in top])
    if top[0][1] >= 0.5 * tot:
        out = W.V["fold"]["back_most"] + " " + _exit_mark(top[0][0], on, items, holds)
        named = {top[0][0]}
    else:
        out = W.V["fold"]["back_spread"] + " " + marks([k for k, _ in top if k in items or k == "goal"])
        named = {k for k, _ in top if k in items or k == "goal"}
    # a new base bought is never hidden behind "…": it is named with its share
    rb = [k for k, q in top if k not in items and k != "goal" and q > 0 and k not in named]
    if rb:
        q = sum(ex[k] for k in rb) / tot
        out += f", {W.V['fold']['rebuy_some']} {_exit_mark(rb[0], on, items)} ({q * 100:.0f}%)".replace("(0%)", "(<1%)")
    return out


def _more_acts(r):
    """'и ещё в среднем N действий без карточек: A ×a, B ×b, ≈ X c на них' (agent 8, C7: the hidden actions named, top two by uses)."""
    n = r.get("actions", 1.0) - 1
    by = dict(r.get("acts_by") or {})
    th = (r.get("then") or {}).get("game_name")
    for nm, q in (r.get("then_shares") or ({th: 1.0} if th else {})).items():  # the first action is said before: not counted again
        if nm in by:
            by[nm] -= q
    top = [(k, v) for k, v in sorted(by.items(), key=lambda kv: -kv[1]) if v >= 0.05][:2]
    nn = f"{n:.0f}" if n >= 2.5 else f"{n:.1f}".replace(".", ",")
    acts = ", ".join(f"{k} ×{v:.1f}".replace(".", ",") for k, v in top)
    spend = r.get("spend") or 0.0
    if spend >= 0.005:
        acts += (", " if acts else "") + W.V["fold"]["more_acts_cost"].replace("{c}", (f"{spend:.0f}" if spend >= 10 else f"{spend:.1f}".replace(".", ",")) + " c")
    if th and top and all(k == th for k, _ in top):  # R06 root reader 6: "Divine Orb … ещё 2,0 действий: Divine Orb ×2,0, ≈ 530 c" read as 3
        cost_ = (f"{spend:.0f}" if spend >= 10 else f"{spend:.1f}".replace(".", ",")) + " c" if spend >= 0.005 else ""
        return W.V["fold"]["more_same"].replace("{a}", th).replace("{n}", nn) + ((", " + W.V["fold"]["more_acts_cost"].replace("{c}", cost_)) if cost_ else "")
    return W.V["fold"]["more_acts"].replace("{n}", nn).replace(": {acts}", (": " + acts) if acts else "").replace("{acts}", acts)


def _union_views(rows):
    vs = {json.dumps(v, sort_keys=True) for r in rows for v in r.get("views") or []}
    return [json.loads(v) for v in sorted(vs)]


def _fits_any(views, card):
    from ._check import fits  # I32's fit test: one concrete item against one card's drawing
    return bool(card) and not card.get("finish_card") and any(fits(v, card) for v in views or [])


def _alike_card(r, s, items):
    """S: the drawn card another row of step `s` leads to that the item(s) behind row `r` fit, or None (a row that names the unwanted mod
    telling it apart, op "reveal", is no look-alike: the card's "рандомный" never holds that mod)"""
    if any(c.get("op") == "reveal" for c in r.get("change") or []):
        return None
    # the cards the step's rows lead to: drawn rows, and folded rows the row cap folded (they land on a drawn card too)
    for o in list(s["outcomes"]) + [x for x in (s.get("folded") or {}).get("rows") or [] if x is not r]:
        c = o.get("to")
        if c in items and c != r.get("to") and _fits_any(r.get("views"), items[c]):
            return c
    return None


def _pair_alike(o, x, items):
    """S: two rows of one step are true look-alikes: the item of one fits the card the other leads to"""
    return (x["to"] in items and _fits_any(o.get("views"), items[x["to"]])) or (o["to"] in items and _fits_any(x.get("views"), items[o["to"]]))


def _merge_equal_folded(f):
    """Folded rows that read the same (equal change) are one row; when the plan takes different next actions on them, the row says both
    with their shares (agent 8, C8: R24 step 3 had two equal rows with other next actions)."""
    by = {}
    out = []
    for r in f.get("rows", []):
        if r.get("to"):
            out.append(r)
            continue
        # equal words are one row (I22): changes that differ only in what the words do not say (an unwanted mod's count on a reroll
        # into a folded item) read the same to a player
        k = W.outcome_words({"change": r["change"], "class": r.get("class", "next")}) or json.dumps(r["change"], sort_keys=True)
        if k not in by:
            by[k] = [r]
            out.append(r)
        else:
            by[k].append(r)
    for k, rs in by.items():
        if len(rs) < 2:
            continue
        m = rs[0]
        tot = sum(r["chance"] for r in rs)
        m["part_max"] = max(r.get("part_max", r["chance"]) for r in rs)  # the likeliest single outcome in the merged row (check I18)
        thens = Counter()
        ex, acts_by, act_n, spend, tf = Counter(), Counter(), 0.0, 0.0, 0.0
        m["holds"] = sorted(set.intersection(*(set(r.get("holds") or ()) for r in rs)))  # J: what every merged outcome holds
        for r in rs:
            thens[(r.get("then") or {}).get("game_name") or ""] += r["chance"]
            for x, q in (r.get("exits") or {}).items():
                ex[x] += q * r["chance"] / (sum(r["exits"].values()) or 1)
            for x, q in (r.get("acts_by") or {}).items():
                acts_by[x] += q * r["chance"]
            act_n += r.get("actions", 1.0) * r["chance"]
            spend += (r.get("spend") or 0.0) * r["chance"]
            tf += (r.get("to_finish") or 0.0) * r["chance"]
        m["chance"], m["exits"] = tot, dict(ex)
        m["max_part"] = max(r.get("max_part", r["chance"]) for r in rs)  # K: the likeliest single outcome inside the joined row
        m["views"] = _union_views(rs)
        m["acts_by"] = {x: q / tot for x, q in acts_by.items()}
        m["actions"], m["spend"], m["to_finish"] = act_n / tot, spend / tot, tf / tot
        m["then_shares"] = {x: q / tot for x, q in thens.items() if x}
        (a, pa), *rest = thens.most_common()
        m["then"] = dict(m.get("then") or {}, game_name=a)
        if rest:
            m["then_split"] = W.V["fold"]["then_split"].replace("{a}", a).replace("{p}", f"{pa / tot * 100:.0f}%").replace("{b}", " / ".join(b for b, _ in rest))
    f["rows"] = sorted(out, key=lambda r: -r["chance"])


def _folded_lines(s, items):
    """The step's outcomes into cards that are not drawn, as lines: each one likelier than FOLD_NAME by itself (what happened, the action
    the plan takes next on it, where it comes back to the board), then the rest as one "прочее" line (how many, where they come back)."""
    f = s["folded"]
    _merge_equal_folded(f)
    for r in list(f.get("rows", [])):
        r["words"] = W.outcome_words({"change": r["change"], "class": r.get("class", "next")}) or r.get("words0") or ""
        # S (dispatcher 2026-11-25): the look-alike mark is decided on items, never on words: the folded item fits the drawing of a card
        # another row of this step leads to, and the plan acts otherwise on it (PLANNER-FAULTS 12)
        alike = _alike_card(r, s, items)
        if alike is not None:
            r["alike_of"] = items[alike]["n"]
            r["words"] += " · " + W.V["op"]["hidden_alt_fold"]
        elif not r.get("to") and not any(c.get("op") == "reveal" for c in r.get("change") or []):
            # its item looks like a drawn card no row of this step leads to, on which the plan acts otherwise: said with that card's number
            c2 = next((k for k, it in items.items() if k != s["on"] and _fits_any(r.get("views"), it)), None)
            if c2 is not None:
                r["alike_of"] = items[c2]["n"]
                r["words"] += " · " + W.V["op"]["hidden_alt_card"].replace("{n}", str(items[c2]["n"]))
        if not r.get("exits"):
            r["exits"] = {r["to"]: 1.0} if r.get("to") else {}
    if any(r.get("_drop") for r in f.get("rows", [])):
        f["chance"] = max(0.0, f.get("chance", 0.0) - sum(r["chance"] for r in f["rows"] if r.get("_drop")))
        f["rows"] = [r for r in f["rows"] if not r.get("_drop")]
    lines, rest, rest_ex, n_rest, rest_then, rest_landed, rest_holds = [], 0.0, Counter(), 0, Counter(), [], None
    for r in f.get("rows", []):
        ex = Counter({k: q * r["chance"] / (sum(r["exits"].values()) or 1) for k, q in r["exits"].items()})
        landed = r.get("to") == "goal" or r.get("to") in items  # it lands on a drawn card or the finish: folded only by the row cap
        # the step window lists every folded outcome: chance, what happened, the next action, where it comes back to the board
        then = r.get("then_split") or (r.get("then") or {}).get("game_name") or ""
        r["then_words"] = then + (" " + _more_acts(r) if then and r.get("actions", 1.0) >= 1.5 else "")
        r["exit_words"] = _exits_words(ex, s["on"], items, landed, r.get("holds") or ())
        r["rebuy"] = ex.get("rebuy", 0.0)
        if r["chance"] >= FOLD_NAME or len(f.get("rows", [])) == 1:  # one outcome alone is named, never "прочее"
            then = (r.get("then") or {}).get("game_name") or ""
            w = r["words"] + ((f", {W.V['fold']['then']} " + r["then_split"]) if r.get("then_split") else (f", {W.V['fold']['then']} {then}" if then else ""))
            if then and r.get("actions", 1.0) >= 1.5:  # more than the one action before it is back on the board: said, never hidden
                w += " " + _more_acts(r)
            lines.append({"chance": r["chance"], "words": w + " · " + _exits_words(ex, s["on"], items, landed, r.get("holds") or ()), "rebuy": ex.get("rebuy", 0.0)})
        else:
            rest += r["chance"]
            rest_ex.update(ex)
            n_rest += 1
            rest_landed.append(landed)
            rest_holds = set(r.get("holds") or ()) if rest_holds is None else rest_holds & set(r.get("holds") or ())
            th = (r.get("then") or {}).get("game_name")
            if th:
                rest_then[th] += r["chance"]
    left = f["chance"] - sum(x["chance"] for x in lines)
    if left > 1e-9:
        # "без своей карточки" only when none of them lands on a drawn card
        kinds = W.V["fold"]["kinds"] if not any(rest_landed) else W.V["fold"]["kinds_plain"]
        w = W.V["folded"] + (f" ({n_rest} {_plural(n_rest, kinds)})" if n_rest > 1 else "")
        if rest_then:
            th, q = rest_then.most_common(1)[0]
            if q >= 0.5 * rest:
                w += f", {W.V['fold']['most_then']} {th}"
        e = _exits_words(rest_ex, s["on"], items, bool(rest_landed) and all(rest_landed), sorted(rest_holds or ()))
        lines.append({"chance": left, "words": w + (" · " + e if e else "") + " " + W.V["fold"]["click"], "rest": True, "rebuy": rest_ex.get("rebuy", 0.0)})
    f["lines"] = lines


def _look(it, st):
    """What the player sees of an item and does with it: its rows, rarity, offer, imprint, and the action used on it."""
    rows = tuple(sorted(r["key"] for r in it["prefixes"] + it["suffixes"] + it.get("offer", [])))
    a = (st or {}).get("action") or {}
    return (it["kind"], it["rarity"], rows, tuple(it.get("imprint_of") or []), a.get("kind"), a.get("game_name"), a.get("label"))


JUNK_TEXTS = ("any mod", "any mod or empty", "empty")


def _is_junk(r):
    return r["any"] and r["text"] in JUNK_TEXTS and r.get("source") != "fractured"


def _table(it, st):
    """an item's outcome table: destination (itself = "again") -> chance; with each destination's class"""
    t = defaultdict(float)
    for o in (st or {}).get("outcomes") or []:
        t[("again" if o["to"] == it["id"] else o["to"], o["class"] if o["to"] != it["id"] else "again")] += o["chance"]
    f = (st or {}).get("folded") or {}
    if f.get("chance"):
        t[("folded", "")] += f["chance"]
    return t


def _merge_junk_only(groups, st_on, board):
    """Cards that take the same action with the same outcome rows and destinations (chances within 0.02) and differ only in their unwanted
    mods are one card: its unwanted slots read "лишний … или пусто" where the members differ. A difference an outcome depends on is never
    hidden: the members' outcome tables must be equal within 0.02 (and their folded chance too)."""
    def key(g):
        it = g[0]
        rows = tuple(sorted(r["key"] for r in it["prefixes"] + it["suffixes"] + it.get("offer", []) if not _is_junk(r)))
        a = (st_on.get(it["id"]) or {}).get("action") or {}
        return (it["kind"], it["rarity"], rows, tuple(it.get("imprint_of") or []), a.get("kind"), a.get("game_name"), a.get("label"))
    by = defaultdict(list)
    for k, g in groups.items():
        if st_on.get(g[0]["id"]) and g[0]["kind"] == "item":
            by[key(g)].append(k)
    for ks in by.values():
        if len(ks) < 2:
            continue
        clusters = []
        for k in ks:
            t = _table(groups[k][0], st_on.get(groups[k][0]["id"]))
            for c in clusters:
                t0 = c[1]
                if set(t) == set(t0) and all(abs(t[x] - t0[x]) <= 0.02 for x in t):
                    c[0].append(k)
                    break
            else:
                clusters.append(([k], t))
        if len(clusters) > 1:  # cards that look alike without their unwanted mods yet act differently: kept apart, all of them
            continue
        for c, _ in clusters:
            if len(c) < 2:
                continue
            merged = [it for k in c for it in groups[k]]
            for k in c[1:]:
                del groups[k]
            groups[c[0]] = merged
            keeper = min(merged, key=lambda it: it["n"])
            for side in ("prefixes", "suffixes"):
                named = [r for r in keeper[side] if not _is_junk(r)]
                jmin = min(sum(1 for r in it[side] if _is_junk(r) and r["text"] == "any mod") for it in merged)
                kmax = max(sum(1 for r in it[side] if _is_junk(r) and r["text"] != "empty") for it in merged)
                tmpl = next((r for it in merged for r in it[side] if _is_junk(r)), None)
                if tmpl is None:
                    continue
                base = {k_: v for k_, v in tmpl.items() if k_ != "tag"}
                junk = [dict(base, text="any mod", key=base["key"].split("|")[0] + "|any mod||")] * jmin
                junk += [dict(base, text="any mod or empty", key=base["key"].split("|")[0] + "|any mod or empty||")] * (kmax - jmin)
                free = max(0, len(keeper[side]) - len(named) - len(junk))
                empt = [dict(base, text="empty", key=base["key"].split("|")[0] + "|empty||")] * free
                keeper[side] = named + junk + empt
            board.setdefault("merged_junk_only", []).append(sorted(it["n"] for it in merged))
    return groups


def _merge_lookalikes(board):
    """One card = one item as the player sees it: drawn items with equal rows that take the same action are one card (the plan told them
    apart by what the card does not show: reported in `board.merged_lookalikes`, a planner-side fault). The kept card's step is the
    uses-weighted mix of their steps."""
    items = board["items"]
    st_on = {s["on"]: s for s in board["steps"]}
    groups = defaultdict(list)
    for it in items:
        groups[_look(it, st_on.get(it["id"]))].append(it)
    # no junk-only merge here: the merge rule is build.py's (model/merge.py); counts are merged there or kept apart
    remap = {}
    for g in groups.values():
        if len(g) < 2:
            continue
        g.sort(key=lambda it: it["n"])
        for it in g[1:]:
            remap[it["id"]] = g[0]["id"]
        if sorted(it["n"] for it in g) not in board.get("merged_junk_only", []):  # a junk-only merge is not a hidden choice
            board.setdefault("merged_lookalikes", []).append([it["n"] for it in g])
    if not remap:
        return
    rm = lambda x: remap.get(x, x)
    for keep_id in set(remap.values()):
        members = [keep_id] + [k for k, v in remap.items() if v == keep_id]
        steps = [st_on[m] for m in members if m in st_on]
        keeper = next(it for it in items if it["id"] == keep_id)
        keeper["visits_per_craft"] = sum(it["visits_per_craft"] for it in items if it["id"] in members)
        vs = {json.dumps(v, sort_keys=True) for it in items if it["id"] in members for v in it.get("views") or []}
        keeper["views"] = [json.loads(v) for v in sorted(vs)]  # every item the merged card stands for (I28)
        if len(steps) < 2:
            continue
        tot = sum(s["uses_per_craft"] for s in steps) or 1.0
        w = {s["on"]: (s["uses_per_craft"] / tot if tot > 0 else 1.0 / len(steps)) for s in steps}
        mix = {}
        for s in steps:
            for o in s["outcomes"]:
                to = rm(o["to"])
                cls = "again" if to == keep_id else o["class"]
                k = (to, cls, json.dumps(o["change"], sort_keys=True) if cls != "again" else "")
                if k not in mix:
                    mix[k] = dict(o, to=to, **{"class": cls}, chance=0.0, change=o["change"] if cls != "again" else [])
                mix[k]["chance"] += w[s["on"]] * o["chance"]
        ks = steps[0]
        f = None
        for s in steps:
            fs = s.get("folded")
            if not fs:
                continue
            f = f or {"chance": 0.0, "cost_per_craft": 0.0, "actions_per_craft": 0.0, "items": 0, "rows": []}
            f["chance"] += w[s["on"]] * fs["chance"]
            f["cost_per_craft"] += fs["cost_per_craft"]
            f["actions_per_craft"] += fs.get("actions_per_craft") or 0.0
            f["items"] = max(f["items"], fs["items"])
            f["rows"] += [dict(r, chance=w[s["on"]] * r["chance"]) for r in fs.get("rows", [])]
        if f:
            f["rows"].sort(key=lambda r: -r["chance"])
        ks.update(outcomes=list(mix.values()), folded=f, uses_per_craft=tot, cost_per_craft=sum(s["cost_per_craft"] for s in steps))
    gone = set(remap)
    board["items"] = [it for it in items if it["id"] not in gone]
    board["steps"] = [s for s in board["steps"] if s["on"] not in gone]
    for s in board["steps"]:
        for o in s["outcomes"]:
            o["to"] = rm(o["to"])
            if o["to"] == s["on"] and o["class"] != "again":
                o["class"], o["change"] = "again", []
        for r in ((s.get("folded") or {}).get("rows") or []):
            if r.get("to"):
                r["to"] = rm(r["to"])
            if r.get("exits"):
                ex = defaultdict(float)
                for k, q in r["exits"].items():
                    ex[rm(k)] += q
                r["exits"] = dict(ex)
        # rows that now say the same thing into the same card are one row
        one = {}
        for o in s["outcomes"]:
            k = (o["to"], o["class"], json.dumps(o["change"], sort_keys=True))
            if k in one:
                one[k]["chance"] += o["chance"]
            else:
                one[k] = o
        s["outcomes"] = list(one.values())
    lay = board["layout"]
    keep_steps = {s["id"] for s in board["steps"]}
    lay["spine"] = list(dict.fromkeys(x for x in lay["spine"] if x == "buy" or x in keep_steps))
    # numbers 1..N again, in the same order; a step is "step N" of card N
    newn = {it["id"]: i + 1 for i, it in enumerate(sorted(board["items"], key=lambda it: it["n"]))}
    for it in board["items"]:
        it["n"] = newn[it["id"]]
    for s in board["steps"]:
        if s["on"] is not None:
            s["n"] = newn[s["on"]]
    board["items"].sort(key=lambda it: it["n"])
    board["steps"].sort(key=lambda s: s["n"])



def _open_into_buy(board):
    """I30 (owner 2026-11-25): the first card after the buy is exactly the item the buy and its opening orbs give. The planner's "open" of
    the bought item (a free look at a market item's mods, an orb on the bought Normal base, Orb of Scouring then an orb) is the buy's
    second half: its outcome table becomes the buy's (scaled by the buy's row into it) and the unopened card is gone. The buy's title
    names the opening orbs; its price and cost add theirs."""
    items = {it["id"]: it for it in board["items"]}
    buy = next((s for s in board["steps"] if s["on"] is None), None)
    if buy is None:
        return
    st_on = {s["on"]: s for s in board["steps"]}
    gone = set()
    for o in list(buy["outcomes"]):
        u = items.get(o["to"])
        op_ = st_on.get(o["to"])
        if not u or not op_ or op_["action"]["kind"] != "open":
            continue
        gn = op_["action"].get("game_name") or ""
        if not gn:
            # the purchase card (dispatcher 2026-11-28, readers): a free look at a bought listing keeps the bought item's card, drawn as the
            # game shows a listing of that base, rarity and item level with every slot "рандомный … или пусто"; its step is the look
            u["purchase"] = True
            continue
        if gn and ", " not in gn:
            # P (dispatcher 2026-11-25): one orb on the bought item is a craft: the bought item keeps its card (a Normal base is known: no
            # rows) and the orb is that card's step with its outcome rows; only a free look (no orb) or a chain of orbs that leaves no item
            # between them (R14: Scouring then Transmutation) is the buy's second half
            u["unopened"] = False
            continue
        into = [s for s in board["steps"] if s is not buy and s["on"] != u["id"] and any(x["to"] == u["id"] for x in s["outcomes"])]
        if into:  # an item that becomes unopened again other than by a new purchase: not a buy's half (reported)
            board.setdefault("open_not_folded", []).append(u["n"])
            continue
        c = o["chance"]
        buy["outcomes"].remove(o)
        for x in op_["outcomes"]:
            if x["to"] == u["id"]:
                board.setdefault("open_not_folded", []).append(u["n"])
                continue
            buy["outcomes"].append(dict(x, chance=c * x["chance"]))
        f = op_.get("folded")
        if f and f.get("chance"):
            bf = buy.get("folded") or {"chance": 0.0, "cost_per_craft": 0.0, "actions_per_craft": 0.0, "items": 0, "rows": []}
            bf["chance"] += c * f["chance"]
            bf["cost_per_craft"] += f["cost_per_craft"]
            bf["actions_per_craft"] = (bf.get("actions_per_craft") or 0.0) + (f.get("actions_per_craft") or 0.0)
            bf["items"] = max(bf["items"], f.get("items") or 0)
            bf["rows"] = (bf.get("rows") or []) + [dict(r, chance=c * r["chance"]) for r in f.get("rows") or []]
            bf["rows"].sort(key=lambda r: -r["chance"])
            buy["folded"] = bf
        a = op_["action"]
        buy["opens"] = {"kind": a["kind"], "game_name": a["game_name"], "label": a.get("label"), "price_each_chaos": a["price_each_chaos"],
                        "uses_per_craft": op_["uses_per_craft"], "cost_per_craft": op_["cost_per_craft"]}
        buy["action"]["price_each_chaos"] += a["price_each_chaos"]
        buy["cost_per_craft"] += op_["cost_per_craft"]
        gone.add(u["id"])
    if not gone:
        return
    board["items"] = [it for it in board["items"] if it["id"] not in gone]
    board["steps"] = [s for s in board["steps"] if s["on"] not in gone]
    lay = board["layout"]
    newn = {it["id"]: i + 1 for i, it in enumerate(sorted(board["items"], key=lambda it: it["n"]))}
    old_sid = {s["id"]: s for s in board["steps"]}
    lay["spine"] = [x for x in lay["spine"] if x == "buy" or (x in old_sid)]
    for it in board["items"]:
        it["n"] = newn[it["id"]]
    for s in board["steps"]:
        if s["on"] is not None:
            s["n"] = newn[s["on"]]
    board["items"].sort(key=lambda it: it["n"])
    board["steps"].sort(key=lambda s: s["n"])


def _shape(ch):
    """A change with its mods' texts left out (I19's shape): look-alike outcomes of one step have equal shapes."""
    return tuple(sorted((c["op"], (c.get("row") or {}).get("side") or "", ((c.get("row") or {}).get("tier") or {}).get("tag") or "", bool((c.get("row") or {}).get("wanted")),
                         (c.get("row") or {}).get("source") or "", bool((c.get("row") or {}).get("any")),
                         tuple(sorted((g["side"], g["tier"]["tag"], g.get("source") or "") for g in c.get("got") or [])),
                         json.dumps(c.get("junk"), sort_keys=True)) for c in ch or []))


def _named_rows(ch):
    """The named (not "any") rows a change adds or rolls, by key: what tells look-alike outcomes apart."""
    out = {}
    for c in ch or []:
        for r in ([c["row"]] if c.get("row") else []) + list(c.get("got") or []):
            if r and not r.get("any"):
                out[r["key"]] = r
    return out


LOOK_P = 0.15  # = build.LOOK_P: look-alike outcomes are as likely within this share
SAME_NEXT = 0.03  # their continuations are equal when their costs to finish differ by less than this share (and the next action is one)


def _group_twins(s, items, st_by_on):
    """Look-alike outcomes of one step (the same change but for the mod's text, as likely within LOOK_P) of which only one is drawn: the
    folded ones join the drawn row, which says "одно из N: A / B / C — дальше одинаково" when they go on alike (the same next action, the
    cost to finish within SAME_NEXT); else the drawn row says the look-alikes go otherwise and the step's list keeps them (agent 8, B).
    Costs no card."""
    f = s.get("folded")
    if not f or not f.get("rows"):
        return
    for o in s["outcomes"]:
        if o["class"] not in ("next", "back", "worse") or not o.get("change") or o.get("merged") or o["to"] not in items:
            continue
        shp, mine = _shape(o["change"]), _named_rows(o["change"])
        twins = [r for r in f["rows"] if not r.get("to") and _shape(r["change"]) == shp
                 and json.dumps(r["change"], sort_keys=True) != json.dumps(o["change"], sort_keys=True) and abs(r["chance"] - o["chance"]) <= LOOK_P * o["chance"]]
        if not twins:
            continue
        nxt = st_by_on.get(o["to"])
        tf = items[o["to"]]["to_finish_chaos"]
        same = [r for r in twins if nxt and (r.get("then") or {}).get("game_name") == nxt["action"].get("game_name")
                and r.get("to_finish") is not None and abs(r["to_finish"] - tf) <= SAME_NEXT * max(tf, 1e-9)]
        apart = [r for r in twins if r not in same]
        diff_mine = [W.row_name(r) for k, r in mine.items() if not all(k in _named_rows(t["change"]) for t in twins)]
        def names(rs):
            return [", ".join(W.row_name(x) for k, x in _named_rows(r["change"]).items() if k not in mine) for r in rs]
        # only twins that differ by one mod each (an unveil's offer is a set of choices, never "one of N")
        if any(c["op"] in ("unveil", "pick") for c in o["change"]) or len(diff_mine) != 1 or any(len([k for k in _named_rows(r["change"]) if k not in mine]) != 1 for r in twins):
            for r in twins:
                r["twin_of"] = True
            o["twin_apart"] = _plural(len(twins), W.V["op"]["twins_apart_n"]).replace("{n}", str(len(twins)))
            continue
        if same and diff_mine:
            first = " / ".join(diff_mine)
            allnames = [first] + [n for n in names(same) if n]
            k = len(allnames)
            o["twins"] = [{"chance": r["chance"], "words": n} for r, n in zip(same, names(same))]
            # the rebuys the joined twins' own way holds ("дальше одинаково": the drawn twin's card stands for them; check I12 counts them)
            o["twin_rebuy"] = sum(q * r["chance"] / (sum((r.get("exits") or {}).values()) or 1) for r in same for k_, q in (r.get("exits") or {}).items()
                                  if k_ in ("rebuy",) or (k_ not in items and k_ != "goal"))
            o["chance"] += sum(r["chance"] for r in same)
            f["chance"] -= sum(r["chance"] for r in same)
            f["rows"] = [r for r in f["rows"] if r not in same]
            o["twin_first"] = first
            o["twin_one_of"] = W.V["op"]["twins_one_of"].replace("{k}", W.V["op"]["twins_k"].get(str(k), str(k))).replace("{names}", " / ".join(allnames))
            o["twin_words"] = W.V["op"]["twins_same"].replace("{n}", str(items[o["to"]]["n"])).replace("{first}", first)
        if apart:
            for r in apart:
                r["twin_of"] = True
            o["twin_apart"] = W.V["op"]["twins_apart"].replace("{names}", " / ".join(n for n in names(apart) if n))
    if f["chance"] <= 1e-9 and not f.get("rows"):
        f["chance"] = 0.0


def _held(it):
    """how many wanted mods at their tier a card holds (L: a card nearer the goal holds more)"""
    if not it:
        return 0
    return sum(1 for r in it["prefixes"] + it["suffixes"] if r.get("wanted") and not r["any"] and (r.get("tier") or {}).get("tag") != "below")


def _kept_earned(src, dst, forced=frozenset()):
    """2026-11-30 (R11 reader: "↶ … остальное набранное на месте" on a full essence reroll): how many wanted mods at tier that the source
    card holds and that were made, not bought fractured, the landing card still holds. ↶ needs one; with none every gain is lost: ↩"""
    if not src or not dst:
        return 0
    have = {r["text"] for r in dst["prefixes"] + dst["suffixes"] if not r["any"]}
    # what stays on the item counts, made or given by another step's essence, a short roll of the asked tier too (R06 reader round 3:
    # "сняло Strength ↩ 17" while the belt kept its Attributes and prefixes); only a lower tier that blocks the family does not
    return sum(1 for r in src["prefixes"] + src["suffixes"] if r.get("wanted") and not r["any"]
               and ((r.get("tier") or {}).get("tag") != "below" or (r.get("tier") or {}).get("rolled_words"))
               and r.get("source") != "fractured" and r["text"] in have and r["text"] not in forced)


def _earned(src, forced=frozenset()):
    """the wanted mods at tier a card holds that were made: not bought fractured, not the mod an essence always gives (it comes back
    with every use of that essence)"""
    if not src:
        return 0
    return sum(1 for r in src["prefixes"] + src["suffixes"] if r.get("wanted") and not r["any"] and (r.get("tier") or {}).get("tag") not in ("below", "essence")
               and r.get("source") != "fractured" and r["text"] not in forced)


def _goes_back(o, s, items, n_on):
    """Y1: a row whose landing gives the item's progress up: a rebuy, or a row into a reroll card drawn before this step's."""
    d = items.get(o["to"])
    # J for drawn rows (agent 19): whether the row goes back follows from the card it lands on, never from the card the step stands on
    # (R08: the same move into card 8 read "→ 8" from card 7 and "↩ 8 заново" from card 13); _gives_up then decides "заново"
    return o["class"] == "rebuy" or o["to"] == "buy" or (d is not None and d["kind"] == "reroll" and o["class"] != "again" and o["to"] != s["on"])


REROLL_K = {e["kind"] for e in W.V["action_kinds"] if e.get("reroll")}


def _gives_up(o, items, board):
    """the wanted rows at their tier the landing card holds that its next action erases (a reroll keeps only its `keeps`); for a row into
    a card that is not a reroll's, every wanted row it holds counts"""
    d = items.get(o["to"])
    if d is None:
        return []
    nxt = next((x for x in board["steps"] if x["on"] == d["id"]), {})
    keep = {r["key"] for r in nxt.get("keeps") or []} | {r["key"] for r in nxt.get("always") or []}
    return [r for r in d["prefixes"] + d["suffixes"] if r.get("wanted") and not r["any"] and (r.get("tier") or {}).get("tag") != "below"
            and r.get("source") != "fractured" and r["key"] not in keep]


def _target_row(board, text, side):
    """The target's requirement row (a plain row or a "one of" group member) a mod of this text satisfies, else None."""
    t = board["target"]
    rows = t["prefixes"] + t["suffixes"] + [r for g in t.get("groups") or [] for r in g["rows"]]
    return next((r for r in rows if not r.get("any") and r["text"] == text and r.get("side", side) == side), None)


def finish(board: dict) -> dict:
    _MEAN[0] = float(board["mean_chaos"])
    _renumber(board)
    _merge_lookalikes(board)
    _open_into_buy(board)
    items = {it["id"]: it for it in board["items"]}
    # a wanted implicit asked at one value ("+# to Strength", roll_min 35) is written with it, on the target and in its finish step
    # (agent 8; R06 "пока не будет +# to Strength" at 9,1% read as nonsense)
    for r in board["target"].get("implicits") or []:
        rm = (r.get("tier") or {}).get("roll_min")
        if rm and len(rm) == 1 and "#" in r["text"]:
            old, new = r["text"], r["text"].replace("#", str(rm[0]))
            r["text"] = new
            for s in board["steps"]:
                if s["action"].get("until"):
                    s["action"]["until"] = s["action"]["until"].replace(old, new)
                for o in s["outcomes"]:
                    for c in o.get("change") or []:
                        if c.get("op") == "finish" and isinstance(c.get("value"), str):
                            c["value"] = c["value"].replace(old, new)
    # 2026-11-30 (R10 reader: the goal's bench mod drew as a rolled one): a target mod the plan makes at the bench is drawn crafted
    bench_t = {(st["action"]["adds"]["text"], st["action"]["adds"].get("side")) for st in board["steps"]
               if st["action"].get("kind") == "bench" and st["action"].get("adds") and st["action"]["adds"].get("source") == "crafted"}
    for r in board["target"]["prefixes"] + board["target"]["suffixes"]:
        if not r.get("any") and not r.get("source") and (r["text"], r.get("side")) in bench_t:
            r["source"] = "crafted"
    # 2026-11-30 (R11/R12 readers): a fractured mod bought at any tier is drawn "любой тир" on every card, as the buy line says, not
    # as the tier of the one start the plan modelled
    m_any = re.search(r"fractured (.+?) \(any tier\)", (board.get("start_buy") or {}).get("name") or "")
    if m_any:
        fam_ = W.short(m_any.group(1))
        for it in board["items"] + [board["target"]]:
            for r in it["prefixes"] + it["suffixes"]:
                if r.get("source") == "fractured" and not r.get("any") and W.short(r["text"]) == fam_:
                    r["tier"] = dict(r.get("tier") or {}, tag="any")
        def _walk(x):  # the same in every step's rows (keeps, changes): "не трогает: Chaos Resistance T1" read as a rule (R11 reader)
            if isinstance(x, dict):
                if x.get("source") == "fractured" and not x.get("any") and isinstance(x.get("text"), str) and W.short(x["text"]) == fam_ and isinstance(x.get("tier"), dict):
                    x["tier"] = dict(x["tier"], tag="any")
                for v_ in x.values():
                    _walk(v_)
            elif isinstance(x, list):
                for v_ in x:
                    _walk(v_)
        _walk(board["steps"])
    # coordinator 2026-11-30 (R11 goal card): a "one of" wish is ONE row in Russian: members of one mod that differ only in tier as one
    # row with the joined range ("(7-10)% increased Mana Reservation Efficiency of Skills"), else "одно из: A / B / C"; the group lists
    # leave the card face (dump/page draw them only in the goal's window: groups_window)
    for r in board["target"]["prefixes"] + board["target"]["suffixes"]:
        if not r.get("any") and r["text"].startswith("one of "):
            mem = [m_.strip() for m_ in r["text"][len("one of "):].split(" / ")]
            shs = [W.short(m_) for m_ in mem]
            if len(set(shs)) == 1:
                nums = [tuple(map(float, x)) for m_ in mem for x in re.findall(r"\((-?[\d.]+)-(-?[\d.]+)\)", m_)[:1]]
                if nums:
                    lo, hi = min(a for a, _ in nums), max(b for _, b in nums)
                    fmt = lambda v: str(int(v)) if v == int(v) else str(v)
                    r["label_text"] = re.sub(r"\((-?[\d.]+)-(-?[\d.]+)\)", f"({fmt(lo)}-{fmt(hi)})", mem[0], count=1)
                else:
                    r["label_text"] = mem[0]
            else:
                r["label_text"] = W.V["summary"]["one_of"] + " " + " / ".join(re.sub(r"^to ", "", x) for x in shs)
    if board["target"].get("groups"):
        board["target"]["groups_window"] = True
    # G1 (agent 9): a finish requirement is said in Russian frame words around its game parts (step title, its row, the goal card)
    for s in board["steps"]:
        fk = (s.get("finish") or {}).get("kind")
        if fk and s["action"].get("until") and not s["action"].get("until_ru"):
            raw_until = s["action"]["until"]
            s["action"]["until"] = W.req_words(s["action"]["until"], fk, until=True)
            s["action"]["until_ru"] = True
            # R06 root reader 6 (and the morning's "+35 vs 42"): with catalyst quality on the item the game shows the implicit scaled; the
            # step says the number the player sees (int(v * (1 + q/100)))
            on_it = next((x for x in board["items"] if x["id"] == s["on"]), None) or {}
            qm = next((re.search(r"(\d+)% or", p) for p in on_it.get("properties") or [] if "Catalyst" in p and re.search(r"(\d+)% or", p)), None)
            vm = re.search(r"([+-]?)(\d+)", raw_until)
            if fk == "implicit" and qm and vm:
                q_ = int(qm.group(1)); v_ = int(vm.group(2))
                s["action"]["until"] += " " + W.V["op"]["quality_shows"].replace("{q}", str(q_)).replace("{v}", vm.group(1) + str(int(v_ * (100 + q_) / 100)))
            for o in s["outcomes"]:
                for c in o.get("change") or []:
                    if c.get("op") == "finish" and isinstance(c.get("value"), str):
                        c["value"] = W.req_words(c["value"], fk)
    for it in board["items"] + [board["target"]]:
        if it.get("properties"):
            it["properties"] = [W.req_words(p, "quality") for p in it["properties"]]
    # how a row names a mod, defined once from the target's first named mod (agent 8, C5)
    _exs = [r for r in board["target"]["prefixes"] + board["target"]["suffixes"] if not r["any"] and r.get("source") != "metamod"]
    # a mod whose short name differs from its card text (a range or a tier): R04 readers saw «X» = «X» with a fractured mod
    ex = next((r for r in _exs if W.row_name(dict(r, source=None)) != r["text"] + (f" [{W.tier_word(r['tier'])}]" if W.tier_word(r["tier"]) else "")), None)
    if ex:
        tw = W.tier_word(ex["tier"])
        board["legend_text"] = W.V["legend"]["names"].replace("{short}", W.row_name(dict(ex, source=None))).replace("{full}", ex["text"] + (f" [{tw}]" if tw else ""))
    for it in board["items"] + [board["target"]]:
        for r in it["prefixes"] + it["suffixes"] + it.get("offer", []) + it.get("implicits", []):
            r["name"] = W.row_name(r)
        it["label"] = W.item_label(it)
        for g in it.get("groups") or []:
            g["heading"] = W.V["card"]["group"].replace("{k}", str(g["at_least"]))
            sides = {r["side"] for r in g["rows"]}
            g["side"] = sides.pop() if len(sides) == 1 else "suffix"
            for r in g["rows"]:
                r["name"] = W.row_name(r)
        it["imprint_names"] = [W.key_names(k) for k in it.get("imprint_of") or []]
    # B1 (agent 10): a mod a step's title names (build.name_forced) that satisfies a target requirement (a "one of" group member
    # included) is never "не нужен": it is drawn as the wanted row, "или лишний суффикс / или пусто" where the card's items may lack it
    for it in board["items"]:
        for r in it["prefixes"] + it["suffixes"]:
            if r.get("named") and not r.get("named_all"):  # rule 1: a row is one mod, never "X или рандомный суффикс"
                for k in ("named", "named_all"):
                    r.pop(k, None)
            if r.get("named"):
                t = _target_row(board, r["named"], r["side"])
                if t is not None:
                    junk = W.V["any_row"][r["side"]] + (" " + W.V["any_row"]["or_empty"] if r["text"] == "any mod or empty" else "")
                    r["named_want"] = {k: t.get(k) for k in ("side", "text", "tier", "source", "range", "affix_name", "req_level")}
                    r["shown"] = t["text"] if r.get("named_all") else W.V["any_row"]["want_or"].replace("{t}", t["text"]).replace("{junk}", junk)
    # an unopened listing (the market sells it Magic or Rare with mods the target does not name): its card has the rarity it is sold at,
    # which is the rarity every item it opens into has
    for s in board["steps"]:
        it = items.get(s["on"])
        if it and it.get("unopened") and not s["action"].get("game_name"):  # a draw, not an orb on a Normal base
            rs = Counter(items[o["to"]]["rarity"] for o in s["outcomes"] if o["to"] in items and o["to"] != it["id"])
            if rs:
                it["rarity"] = rs.most_common(1)[0][0]
    # an unopened listing's mods are not known until it is looked at: its slots are "any mod or empty", never drawn empty
    for it in board["items"]:
        if it.get("unopened"):
            for side in ("prefixes", "suffixes"):
                rows = [dict(r, text="any mod or empty", name=W.V["any_row"]["any_or_empty"]) if r["any"] and r["text"] == "empty" else r for r in it[side]]
                if it["rarity"] == "Magic":  # a Magic item holds one prefix and one suffix
                    named = [r for r in rows if r["text"] != "any mod or empty"]
                    rows = named or rows[:1]
                it[side] = rows
    for it in board["items"]:  # the purchase card is an item with unknown slots now, not an unopened state
        if it.get("purchase"):
            it["unopened"] = False
            it["kind"] = "start"
            # its one item is the listing as sold: the rarity the look shows, every slot unknown (the planner's state is "unopened")
            it["views"] = [{"rarity": it["rarity"], "unopened": False, "offer": [], "imprints": 0, "imprint_of": [],
                            "prefix": [f"prefix|{r['text']}||" if r["any"] else r["key"] for r in it["prefixes"] if r["text"] != "empty"],
                            "suffix": [f"suffix|{r['text']}||" if r["any"] else r["key"] for r in it["suffixes"] if r["text"] != "empty"]}]
    # a Normal item has no mods: its card draws none, as the game shows it (owner 2026-11-25: no text about the item beside it)
    for it in board["items"]:
        if it["rarity"] == "Normal" and it["kind"] != "goal":
            for side in ("prefixes", "suffixes"):
                it[side] = [r for r in it[side] if not r["any"]]
    for s in board["steps"]:
        _merge_rows(s, items)
    # how many rows (of other cards' steps) reach each card: a row that is the only way to its card is never folded (a card reached by
    # no row cannot be followed)
    inc = Counter(o["to"] for s in board["steps"] for o in s["outcomes"] if o["to"] in items and o["to"] != s["on"])
    # the spine's next card is never folded: the main way is drawn row by row
    sid_on = {x["id"]: x["on"] for x in board["steps"]}
    sp = [x for x in board["layout"]["spine"] if x in sid_on]
    spine_next = {a: sid_on[b] for a, b in zip(sp, sp[1:])}
    flow_in = defaultdict(lambda: defaultdict(float))  # per card: arrivals per craft by step (drawn rows)
    for s in board["steps"]:
        for o in s["outcomes"]:
            if o["to"] in items and o["to"] != s["on"]:
                flow_in[o["to"]][s["id"]] += o["chance"] * s["uses_per_craft"]
    top_into = {k: max(v.items(), key=lambda kv: kv[1])[0] for k, v in flow_in.items() if v}
    for s in board["steps"]:
        os_ = s["outcomes"]
        os_.sort(key=lambda o: (ORDER[o["class"]], -o["chance"]))
        # at most K_ROWS rows: the likeliest, and every row that is the only way to its card; the rest join "прочее" (they keep their
        # destination there)
        main = [o for o in os_ if o["class"] != "again"]
        if len(main) > K_ROWS:
            # never folded: the only way to a card, the spine's next card, the finish (a craft must be seen to end), a row of 20% or more
            # L(1) (dispatcher 2026-11-25): a row onto a drawn card nearer the goal than this step's card (more wanted mods at their tier)
            # is never folded, whatever its chance; and the step that sends a card most of its arrivals keeps its row there (L(2))
            sole = [o for o in main if (o["to"] in items and o["to"] != s["on"] and (inc[o["to"]] == 1 or spine_next.get(s["id"]) == o["to"]
                                                                                       or _held(items[o["to"]]) > _held(items.get(s["on"]))
                                                                                       or top_into.get(o["to"]) == s["id"]))
                    or o["to"] == "goal" or (o["to"] in items and items[o["to"]].get("finish_card")) or o["chance"] >= FOLD_ROW
                    or o["to"] in items]  # 2026-11-30 (readers: "и ещё N (по клику)" is a place to stop): a row onto a drawn card is never folded; only rows onto items with no card fold
            rest = sorted([o for o in main if o not in sole], key=lambda o: -o["chance"])
            keep = sole + rest[:max(0, K_ROWS - 1 - len(sole))]
            extra = [o for o in main if o not in keep]
            for o in extra:
                if o["to"] in items and o["to"] != s["on"]:
                    inc[o["to"]] -= 1
            f = s.get("folded") or {"chance": 0.0, "cost_per_craft": 0.0, "items": 0, "rows": []}
            for o in extra:
                f["chance"] += o["chance"]
                f["rows"].append({"chance": o["chance"], "change": o["change"], "to": o["to"], "class": o["class"], "views": o.get("views") or [],
                                  "words0": (W.alt_words(o["alt_texts"], full=True) if o.get("alt_texts") else o.get("alt_words") or "") or (W.V["op"]["back_reroll"] if o.get("merged") and not o["change"] else "")})
            f["rows"].sort(key=lambda r: -r["chance"])
            s["folded"] = f
            s["outcomes"] = [o for o in os_ if o not in extra]
        cut = [o for o in s["outcomes"] if o.get("alt_list") and o.get("alt_texts")]
        if len(cut) == 1 and not (s.get("folded") or {}).get("chance"):  # the step's only cut row, beside no "…" row is everything its other rows are not: said so, not counted (NOTES 10 B)
            cut[0]["alt_words"] = W.alt_words(cut[0]["alt_texts"], rest=True)
        if s.get("folded"):
            _merge_equal_folded(s["folded"])  # equal folded rows are one row before look-alikes are matched by chance
        _group_twins(s, items, {x["on"]: x for x in board["steps"]})
        # I (dispatcher 2026-11-25): a reroll row that lands on one drawn card names the item it gives in the words the step's other rows
        # use: where they count the unwanted mods, it counts them too, off the card it lands on ("рандомный суффикс или пусто" for the
        # card's open slots), never "не как в строках выше"
        # (only a row that would say "ничего нужного не выпало" alone beside rows that say it with their unwanted mods)
        if any(c.get("op") == "reroll" and not c.get("got") and any((c.get("junk") or {}).values()) for o in s["outcomes"] for c in o["change"]):
            for o in s["outcomes"]:
                d = items.get(o["to"])
                if d is None or o.get("merged") or o.get("alt_words") or o.get("alt_texts"):
                    continue
                for c in o["change"]:
                    if c.get("op") == "reroll" and not c.get("got") and not any((c.get("junk") or {}).values()):
                        c["junk"] = {sd: sum(1 for r in d[sd + "es"] if r["text"] == "any mod" and r.get("source") != "fractured") for sd in ("prefix", "suffix")}
                        c["junk_or"] = {sd: sum(1 for r in d[sd + "es"] if r["text"] == "any mod or empty") for sd in ("prefix", "suffix")}
        # 2026-11-30 (R08 reader: "…, рандомный суффикс → 6" where card 6 draws one random suffix and two "или пусто"): a reroll row's
        # count of unwanted mods on a side where its landing card has open "или пусто" slots is said as the card draws that side
        for o in s["outcomes"]:
            d = items.get(o["to"])
            if d is None or o.get("alt_words") or o.get("alt_texts"):
                continue
            for c in o["change"]:
                if c.get("op") != "reroll" or not any((c.get("junk") or {}).values()):
                    continue
                for sd in ("prefix", "suffix"):
                    n_or = sum(1 for r in d[sd + "es"] if r["text"] == "any mod or empty")
                    if n_or and (c.get("junk") or {}).get(sd):
                        # said by the card itself (round 1 on new items: "рандомный суффикс, 2 рандомных суффикса или пусто" read two ways)
                        c["junk"][sd] = 0
                        c.setdefault("like_card", {})[sd] = "self" if o["to"] == s["on"] else d["n"]  # R04 reader: never "как на карточке 4" on card 4
                        nm_ = [W.row_name(r) if r["text"] == "any mod" else W.count_word(1, sd) + " " + W.V["any_row"]["or_empty"]
                               for r in d[sd + "es"] if r["text"] in ("any mod", "any mod or empty") and r.get("source") != "fractured"]
                        if nm_:
                            c.setdefault("like_rows", {})[sd] = ", ".join(nm_)
        # 2026-11-30 (w0049-ring reader: "Evasion, 2 рандомных суффикса" read as fitting an item with a random prefix too): where some row
        # of the step speaks of a side's random mods, a reroll row that lands with none there says "без рандомных …"
        rr = [c for o in s["outcomes"] for c in o["change"] if c.get("op") == "reroll" and not o.get("alt_words") and not o.get("alt_texts")]
        spoken = {sd for c in rr for sd in ("prefix", "suffix") if (c.get("junk") or {}).get(sd) or (c.get("like_card") or {}).get(sd) or (c.get("junk_or") or {}).get(sd)}
        if len(rr) > 1:
            for c in rr:
                if not any((c.get("junk") or {}).values()) and not c.get("like_card") and not any((c.get("junk_or") or {}).values()):
                    continue  # a row that names no random mod at all stays as it is (the step's "nothing" row)
                c["junk_zero"] = [sd for sd in ("prefix", "suffix") if sd in spoken and not (c.get("junk") or {}).get(sd)
                                  and not (c.get("like_card") or {}).get(sd) and not (c.get("junk_or") or {}).get(sd)]
        for o in s["outcomes"]:
            o["words"] = o["alt_words"] if o.get("alt_words") else "" if o["class"] == "again" and not o.get("change") else W.outcome_words(o)
            # (a) the tell of the card a row lands on is said in the row too ("рандомный суффикс — это Attack Speed"): a player reads
            # which card he holds off his item, not off the card's number (R14 root reader, 86 -> 88)
            d_ = items.get(o["to"])
            if d_ and o.get("words") and o["to"] != s["on"]:
                for r_ in d_["prefixes"] + d_["suffixes"]:
                    if r_.get("tell") and r_["tell"] not in o["words"]:
                        o["words"] += " (" + W.V["any_row"]["tell_row"] + W.V["any_row"]["tell"].replace("{junk}", W.V["any_row"][r_["side"]]).replace("{t}", r_["tell"]) + ")" if not o.get("merged") or o["change"] else W.V["op"]["back_reroll"] if o["class"] == "back" else ""
            o["caption"] = None
            if o.get("twin_words"):
                w0 = o["words"]
                o["words"] = (w0.replace(o["twin_first"], o["twin_one_of"], 1) if o["twin_first"] in w0 else w0 + " · " + o["twin_one_of"]) + " — " + o["twin_words"]
            if o.get("twin_apart"):
                o["words"] += " · " + o["twin_apart"]
            # LOOP: an "again" row of a reroll whose landing holds a wanted mod the card does not draw: the next reroll erases it, said so
            if o["class"] == "again" and s["action"]["kind"] in REROLL_K and s["on"] in items:
                drawn_ = {r["key"] for r in items[s["on"]]["prefixes"] + items[s["on"]]["suffixes"]}
                gone_ = [c for c in o.get("change") or [] if c.get("op") == "reroll" for g in c.get("got") or [] if g["key"] not in drawn_]
                if gone_ and o.get("words"):
                    o["words"] += ", " + W.V["op"]["again_loses"]
        # equal words, other destinations: each says what its card holds that the others lack
        byw = defaultdict(list)
        for o in s["outcomes"]:
            byw[o["words"]].append(o)
        for wds, os2 in byw.items():
            if len(os2) < 2 or any(o["to"] not in items for o in os2):
                continue
            caps = {}
            for o in os2:
                others = [x for x in os2 if x is not o]
                diffs = [_card_diff(items[x["to"]], items[o["to"]]) for x in others]
                caps[id(o)] = min(diffs, key=len) if all(diffs) else ""
            if True:  # a shortest difference against ONE sibling does not tell a card from all of them: the whole counts are said
                # the merge rule keeps cards apart by their random counts (model/merge.py, variant b): siblings that differ only there are
                # told apart by the whole count of each side, said for every one of them (a shortest difference repeats on several cards)
                full = {id(o): _count_caption(items[o["to"]], [items[x["to"]] for x in os2 if x is not o]) for o in os2}
                if all(full.values()) and len(set(full.values())) == len(full):
                    caps = full
            if all(c and c.count(",") <= 3 for c in caps.values()) and len(set(caps.values())) == len(caps):
                for o in os2:
                    o["caption"] = _new_parts(caps[id(o)], wds)
                    o["words"] = (wds + " · " if wds and o["caption"] else wds) + o["caption"]
                continue
            # the player sees one result and cannot tell where it should go (the plan decides by what the card does not show): one row,
            # to the destination most of them take; the split is a planner-side fault, reported in the board's stats
            # the row kept is the heaviest among those that are the only way to their card, else the heaviest
            sole = [o for o in os2 if o["to"] != s["on"] and inc[o["to"]] == 1]
            main = max(sole or os2, key=lambda o: o["chance"])
            st_by_on = {x["on"]: x for x in board["steps"]}
            for o in list(os2):
                # a row that is the only way to its card stays, saying the plan takes another action there on an item that looks the
                # same (the card would otherwise be reached by no row; planner-side: `hidden_choices`)
                if o is not main and o["to"] != s["on"] and inc[o["to"]] == 1 and o["to"] in st_by_on:
                    o["caption"] = W.V["op"]["hidden_alt"] + " " + W.step_title(st_by_on[o["to"]])
                    o["words"] = (wds + " · " if wds else "") + o["caption"]
                    os2.remove(o)
            for o in os2:
                if o is not main:
                    if o["to"] != s["on"]:
                        inc[o["to"]] -= 1
                    main["chance"] += o["chance"]
                    s["outcomes"].remove(o)
                    s.setdefault("_merged_away", []).append((o, main))
            board.setdefault("hidden_choices", []).append({"step": s["n"], "words": wds, "to": [items[o["to"]]["n"] for o in os2], "chance": [round(o["chance"], 4) for o in os2]})
        # into a card whose next action rerolls (it draws only what that action keeps): the wanted rows the item held that the card does
        # not draw are said, so the card does not look as if this step took them
        for o in s["outcomes"]:
            if o["to"] in items and o["to"] != s["on"] and s["on"] in items and items[o["to"]]["kind"] == "reroll" and o["class"] != "again" \
                    and items[o["to"]]["n"] > items[s["on"]]["n"] and not (any(c.get("op") == "reroll" for c in o["change"]) or s["action"]["kind"] in REROLL_K):  # forward only; a reroll
                # already took what the card above held (D, dispatcher 2026-11-25: R08/R09 step 2 "сотрёт MS T1" on an Essence row)
                have = {(r["side"], r["text"]) for r in items[o["to"]]["prefixes"] + items[o["to"]]["suffixes"]}
                gone = {c["row"]["key"] for c in o["change"] if c.get("op") == "remove" and c.get("row")}
                nxt = next((x for x in board["steps"] if x["on"] == o["to"]), {})
                back = {a["text"] for a in nxt.get("always") or []}  # what the next action gives back every time is not lost
                lost = [r for r in items[s["on"]]["prefixes"] + items[s["on"]]["suffixes"] if r["wanted"] and not r["any"] and (r["side"], r["text"]) not in have and r["key"] not in gone and r["text"] not in back]
                if lost:
                    o["words"] = (o["words"] + " · " if o["words"] else "") + W.V["fold"]["erased_next"] + ": " + ", ".join(W.row_name(r) for r in lost)
        n_on = items[s["on"]]["n"] if s["on"] in items else 0
        # C2 (agent 8): a row that says "нужного нет" alone, in a step whose other rows say "нужного нет, <the unwanted mods>", is the
        # rest of those layouts: said so, so that one phrase never means two things in one step
        none_ = W.V["op"]["reroll_none"]
        if any(o.get("words", "").startswith(none_ + ",") for o in s["outcomes"]):
            for o in s["outcomes"]:
                w = o.get("words") or ""
                if re.search(re.escape(none_) + r"(?!,)", w):
                    o["words"] = re.sub(re.escape(none_) + r"(?!,)", W.V["op"]["reroll_none_other"], w)
        # C3 (agent 8) / Y1 (agent 9): every row that sends the item back (a reroll card before this one, or a rebuy: the item's progress is
        # given up) says why, from the model's rows, per landing the row holds: what the action added fills the side while a wanted mod of
        # that side is still missing ("нет места для X"); else a wanted family's mod below its tier took the family's place ("место
        # занято"); else it is only the plan's cost comparison ("довести дороже, чем начать заново")
        for o in s["outcomes"]:
            on_it = items.get(s["on"]) or items.get(o["to"])  # J: the buy's rows are judged like any other (by what they land on)
            back_only = o["class"] == "back" and not _goes_back(o, s, items, n_on)  # a dearer card that is not a restart: the fact only
            if not (_goes_back(o, s, items, n_on) or back_only) or not on_it or o.get("why"):
                continue
            if o["class"] != "rebuy" and o["to"] != "buy" and not _gives_up(o, items, board):
                continue  # E (dispatcher 2026-11-25): nothing wanted is held, nothing is given up: no reason, no "заново"
            land_it = items.get(o["to"]) or on_it  # a Regal Orb makes it Rare: the landing's rarity sets the room (w0025-belt card 16)
            cap = 3 if land_it["rarity"] == "Rare" else 1
            def have(side):
                return len([x for x in on_it[side] if x["text"] not in ("empty", "any mod or empty")])
            def miss(side):
                return [t for t in board["target"][side] if not t["any"] and t.get("source") not in ("crafted", "metamod") and not any(x["text"] == t["text"] and not x["any"] for x in on_it[side])]
            whys = []
            for ch in (o.get("alt_changes") or [o.get("change") or []]):
                why = ""
                adds = [c["row"] for c in ch if c.get("op") == "add" and c.get("row")]
                # N (dispatcher 2026-11-25): one cause, one wording, in this order: a wanted mod's group taken by a lower tier; the side
                # full while a wanted mod of it is missing; else a wanted mod at tier given up for cost ("довести дороже")
                r = next((r for r in adds if r.get("wanted") and (r.get("tier") or {}).get("tag") == "below"), None)
                fam = lambda x: x["key"].split("|")[1] if x.get("key") else x["text"]
                want = r and next((t for t in board["target"][r["side"] + "es"] if fam(t) == fam(r) or W.short(t["text"]) == W.short(r.get("hashed") or r["text"])), None)
                if want:
                    why = W.V["op"]["why_family"].replace("{tier}", W.tier_word(want["tier"]))
                for side in ("prefixes", "suffixes"):
                    if why:
                        break
                    n_add = len([r for r in adds if r["side"] + "es" == side])
                    n_rem = len([c for c in ch if c.get("op") == "remove" and c.get("row") and c["row"]["side"] + "es" == side])
                    # the wanted mods missing AFTER the move (2026-11-30, R11: "добавило X — нет места для X"): one the move adds at its tier
                    # is not missing; one the move removes is
                    rem_t = {c["row"]["text"] for c in ch if c.get("op") == "remove" and c.get("row")}
                    add_t = {a["text"] for a in adds if (a.get("tier") or {}).get("tag") != "below"}
                    gone = [t for t in board["target"][side] if not t["any"] and t.get("source") not in ("crafted", "metamod") and t["text"] in rem_t and t["text"] not in add_t]
                    miss_after = [t for t in miss(side) if t["text"] not in add_t] + [t for t in gone if t not in miss(side)]
                    if n_add and have(side) + n_add - n_rem >= cap and miss_after and land_it["rarity"] == "Rare":  # a Magic item's room grows with
                        # a Regal Orb: never "заполнены" there (R13 root reader 6, cards 278/282/287/290)
                        nm_ = Counter(W.row_name(dict(t, source=None)) for t in miss_after)
                        one_ = W.V["summary"]["one_of"]
                        def _n(nm, k):  # a two-pick group said once: "два из: Fire / Cold / Lightning" (R13 reader 6, card 25)
                            return (W.V["op"]["k_of"].get(str(k), str(k)) + nm[len(one_):]) if k > 1 and nm.startswith(one_) else ", ".join([nm] * k)
                        why = W.V["op"]["why_full"].replace("{t}", ", ".join(_n(nm, k) for nm, k in nm_.items())).replace("{sides}", W.V["op"]["sides_" + side])
                        break
                if not why:
                    r = next((r for r in adds if r.get("wanted") and (r.get("tier") or {}).get("tag") == "below"), None)
                    want = r and next((t for t in board["target"][r["side"] + "es"] if W.short(t["text"]) == W.short(r["text"])), None)
                    if want:
                        why = W.V["op"]["why_family"].replace("{tier}", W.tier_word(want["tier"]))
                if why:  # Q (dispatcher 2026-11-25): a row carries its cause only; "довести дороже" is the erasing step's (window note)
                    whys.append(why.replace(" — " + W.V["dest"]["restart"], ""))
            if not whys:
                continue
            if back_only:  # the item is not given up there: the slot or family fact without "заново", never the cost comparison
                whys = [w.replace(" — " + W.V["op"]["why_cost"].split()[-1], "") for w in whys if w != W.V["op"]["why_cost"]]
                if not whys:
                    continue
            why = "; ".join(dict.fromkeys(whys))
            o["why"] = why
            o["words"] = (o["words"] + " — " if o.get("words") else "") + why
        for o in s["outcomes"]:
            # B2 (agent 10): ↩ marks exactly the rows that give the item's progress up, i.e. the rows that say "заново"; every other move
            # to a card is → (the old 5%-of-mean threshold on a number the board does not show is gone, and so is ↘)
            if o["class"] in ("next", "back", "worse") and o["to"] in items:
                # Q (dispatcher 2026-11-25): ↩ "набранное потеряно" iff the step's card holds a wanted mod at tier and the item it gives holds
                # fewer; never by what the next step will do with it
                h0 = _held(items.get(s["on"]))
                # 2026-11-30 (R10/R11 readers: an essence that wipes a made Life was "→" on one card, "↶" on another): a row goes back when
                # the item it gives lacks a wanted mod at tier that this card's item had made (not bought fractured), or holds fewer
                src_it = items.get(s["on"])
                _fz = frozenset(r["text"] for r in s.get("always") or [])  # the step's own forced mod comes back every use: no gain, no loss
                o["class"] = "back" if (h0 > 0 and _held(items[o["to"]]) < h0) or _earned(items[o["to"]], _fz) < _earned(src_it, _fz) else "next"
                # (4) coordinator 2026-11-30: a gain is never a loss mark: a row that adds, upgrades or fractures a wanted mod and removes none
                ch_ = o.get("change") or []
                if o["class"] == "back" and any(c.get("op") in ("add", "upgrade", "upgrade_roll", "fracture") and (c.get("row") or {}).get("wanted") for c in ch_) \
                        and not any(c.get("op") in ("remove", "downgrade", "reroll", "rebuy") for c in ch_):
                    o["class"] = "next"
                # a loop card (one full reroll standing for many items) draws the item as it enters, not this landing: a row loses
                # something only by what it removes itself; what the reroll there will erase is said in its words
                if o["class"] == "back" and (items[o["to"]].get("loop_items") or 0) > 1 and not any(
                        c.get("op") in ("remove", "downgrade", "rebuy") or (c.get("op") == "reroll") for c in o.get("change") or []):
                    o["class"] = "next"
                    o["restart"] = False
                    if o.get("words") and "перекат сотрёт" not in o["words"]:
                        o["words"] += " — " + W.V["op"]["loop_erases"].replace("{n}", str(items[o["to"]]["n"]))
                o["restart"] = o["class"] == "back"
                # two marks (dispatcher 2026-11-28): ↩ when every wanted mod the card held is gone, ↶ when some stay (one mod lost)
                full_reroll = s["action"].get("kind") in REROLL_K and not [r for r in s.get("keeps") or [] if r.get("source") != "fractured"]
                if o["class"] == "back" and not full_reroll and _kept_earned(items.get(s["on"]), items[o["to"]], _fz) > 0:
                    o["glyph"] = "back_part"
                else:
                    o.pop("glyph", None)
            o["label"] = W.jump_label(o["words"], items[o["to"]]) if o["to"] in items and o["class"] in ("next", "back", "worse") else ""
        # R4 (proof round 2): two rows that say the same outcome but go different ways (one to a card, one to a new base) are a choice
        # the plan makes on what the player cannot see: the less likely says so
        base_w = defaultdict(list)
        for o in s["outcomes"]:
            if o.get("words") and o["class"] != "again":
                base_w[o["words"].split(" — ")[0].split(", " + W.V["op"]["rebuy"])[0]].append(o)
        for os2 in base_w.values():
            if len(os2) > 1 and len({o["to"] for o in os2}) > 1 and any(o["to"] not in items for o in os2):
                for o in sorted(os2, key=lambda x: -x["chance"])[1:]:
                    # S: said only when the two items are one to the player (one fits the card the other leads to)
                    pair = next((x for x in os2 if x is not o and x["to"] != o["to"] and _pair_alike(o, x, items)), None)
                    if pair is not None:
                        o["alike_of"] = items[pair["to"] if pair["to"] in items else o["to"]]["n"]
                        o["words"] += " · " + W.V["op"]["hidden_alt_row"]
        if s.get("folded"):
            _folded_lines(s, items)
        s["title"] = W.step_title(s)
        m_h = re.match(r"Harvest: Reforge (\w+)", s["title"])
        if m_h:  # the in-game craft text (claims harvest_reforge.yaml quotes it; R04 root reader 8: "Reforge Life" is no in-game name)
            t_ = m_h.group(1)
            game_ = (f"Reforge an Influenced Rare item with random modifiers, including a Influence modifier" if t_ == "Influence"
                     else f"Reforge a Rare item with random modifiers, including a {t_} modifier")
            s["title"] = s["title"].replace(m_h.group(0), m_h.group(0) + " («" + game_ + "»)", 1)
        if s["on"] in items and items[s["on"]].get("rarity") == "Normal" and W.V["op"]["always"] in s["title"]:
            s["title"] = s["title"].replace(W.V["op"]["always"], W.V["op"]["always_normal"])  # an essence on a Normal item makes it Rare
        if s["on"] is None and s.get("opens"):  # I30: the buy and its opening orbs are one step of the buy
            gn = s["opens"]["game_name"]
            s["title"] = W.V["buy_title"]["then"].replace("{a}", gn) if gn else W.V["buy_title"]["look"]
        bb = board.get("buy") or {}
        if s["on"] is None and bb.get("base") and s["action"]["kind"] in ("buy", "open"):
            # 2026-11-30 (R12/R11 readers: the buy named no item): the buy says what is bought, the card under it shows its mods
            first = next((items[o["to"]] for o in s["outcomes"] if o["to"] in items), None)
            sb_ = board.get("start_buy") or {}
            if sb_.get("name"):  # 2026-11-30 (R11 reader): the buy says what the price is for, as the summary does (one text, no T1 vs any tier)
                what = _buy_words(sb_["name"], board)
            else:
                what = f"{bb['base']} · {bb.get('rarity')} · {W.V['buy_ilvl']} {bb.get('item_level')}"  # as the card head writes it
                if first:  # what a search must hold: the influence and the fractured mods of the item it gives (R10/R06 readers)
                    what += "".join(f" · {i}" for i in first.get("influences") or [])
                    frac = [W.row_name(r) for r in first["prefixes"] + first["suffixes"] if r.get("source") == "fractured" and not r["any"]]
                    if frac:
                        what += " · " + ", ".join(frac)
            t0 = W.V["action"]["buy"]
            if s["title"].startswith(t0):
                s["title"] = t0 + ": " + what + s["title"][len(t0):]
            src_ = str(sb_.get("source") or "")
            if src_.startswith("made with") and "Awakener" in src_:
                # R20 root reader 6: the assembled start is a step of the buy: what to buy and what the Awakener's Orb makes of it
                parts_ = src_.split(": ", 1)[1] if ": " in src_ else src_
                parts_ = re.sub(r"Rare with an? (\w+) mod", r"Rare с модом \1", parts_).replace("ilvl", W.V["buy_ilvl"])
                s["title"] += " — " + W.V["buy_awakener"].replace("{parts}", parts_)
            gn_ = (s.get("opens") or {}).get("game_name") or ""
            if gn_:
                # R14 root reader 5 (13:10): a bought Magic item, then Scouring and Transmutation read as a contradiction and its rows as
                # another card's; the chain is said as what it does, and the rows as the outcomes of its last orb
                acts_ = [a.strip() for a in gn_.split(W.V["buy_then_sep"])]
                if acts_ and acts_[0] == "Orb of Scouring" and "Normal" not in what:
                    s["title"] += " " + W.V["buy_scour_note"]
                s["title"] += " " + W.V["buy_rows_note"].replace("{a}", acts_[-1])
        if s["action"]["kind"] == "pick" and s["on"] in items:
            # "Pick N" takes the N-th offered mod (in the card's offer order): the step names it, and the row says it was taken even when
            # the card after it draws that mod as an unwanted one
            import re as _re
            mk = _re.search(r"(\d+)", s["action"].get("label") or "")
            offer = items[s["on"]].get("offer") or []
            if mk and 0 < int(mk.group(1)) <= len(offer):
                picked = offer[int(mk.group(1)) - 1]
                s["title"] += ": " + W.V["op"]["pick_this"] + " " + W.row_name(dict(picked, source=None))
                for o in s["outcomes"]:
                    if o["class"] != "again" and not any(c["op"] == "pick" for c in o["change"]):
                        o["change"] = [{"op": "pick", "row": dict(picked, source=None), "keeps": [], "always": [], "got": [], "count": 1, "value": None}]
                        o["words"] = W.outcome_words(o)
        s["notes"] = W.step_notes(s)
        # Q: a reroll step that takes away wanted mods at tier says so once, with the plan's reason, in its window
        if s["action"]["kind"] in REROLL_K and s["on"] in items and (any(o["class"] == "back" for o in s["outcomes"]) or "↩" in " ".join(x["words"] for x in (s.get("folded") or {}).get("lines") or [])):
            keep = {r["key"] for r in (s.get("keeps") or []) + (s.get("always") or [])}
            lost = [r for r in items[s["on"]]["prefixes"] + items[s["on"]]["suffixes"] if r.get("wanted") and not r["any"]
                    and (r.get("tier") or {}).get("tag") != "below" and r.get("source") != "fractured" and r["key"] not in keep]
            if lost:
                s.setdefault("notes", []).append(W.V["op"]["erase_note"].replace("{mods}", ", ".join(W.row_name(r) for r in lost)))
        ad = s["action"].get("adds")
        if s["action"]["kind"] == "bench" and ad and not ad.get("wanted") and ad.get("source") == "crafted":
            for o in s["outcomes"]:
                dt = items.get(o["to"])
                if o["class"] == "again" or not dt:
                    continue
                side = ad["side"] + "es"
                if ad["side"] in ("prefix", "suffix") and len([x for x in dt[side] if x["text"] not in ("empty", "any mod or empty")]) >= (3 if dt["rarity"] == "Rare" else 1):
                    nx = next((x for x in board["steps"] if x["on"] == dt["id"]), None)
                    if nx and nx["action"]["kind"] in ("exalt", "augment", "veiled_exalt", "currency"):
                        s["notes"].append(W.V["block"]["fills_" + ad["side"]].replace("{act}", nx["action"].get("game_name") or W.V["action"].get(nx["action"]["kind"], "")))
                break
            # R (dispatcher 2026-11-25): "блокирует: X" only where a mod group other than the crafted mod's own is kept out; where the craft
            # only takes its own group's place, its use is to fill the side: that one note carries the chance figures
            bl = s.get("blocks") or {}
            if bl and all(W.short(t) == W.short(ad["text"]) or W.short(t) == W.short(ad.get("hashed") or "") for t in bl.get("family") or []):
                fig = W.block_figures(bl)
                s["notes"] = [n for n in s["notes"] if not n.startswith(W.V["block"]["head"])]
                fills = [i for i, n in enumerate(s["notes"]) if n.startswith(W.V["block"]["fills_" + ad["side"]].split(":")[0])]
                if fig and fills:
                    s["notes"][fills[0]] += " — " + fig
                elif fig:
                    s["notes"].append(W.V["block"]["fills_" + ad["side"]].split(":")[0] + " — " + fig)
            rm = [x for x in board["steps"] if x["action"]["kind"] == "remove_crafted" and x["on"] in items
                  and any(r.get("key") == ad.get("key") for r in items[x["on"]]["prefixes"] + items[x["on"]]["suffixes"])]
            # it stays when the cards that finish the mods hold it; else the step that removes it is named; else nothing is said
            fin_ids = {x["id"] for x in board["items"] if x.get("finish_card")}
            pre = [items[x["on"]] for x in board["steps"] if x["on"] in items and not items[x["on"]].get("finish_card")
                   and any(o["to"] == "goal" or o["to"] in fin_ids for o in x["outcomes"])]
            if pre and all(any(r.get("key") == ad.get("key") for r in p_["prefixes"] + p_["suffixes"]) for p_ in pre):
                s["notes"].append(W.V["block"]["stays"])
            elif rm:
                # F2 (dispatcher 2026-11-25): only the steps the craft reaches from this step while the mod is still on the item: the bench
                # removals, and an action that takes it off with the rest (an essence, a scour) where that is where the way goes
                st_on = {x["on"]: x for x in board["steps"] if x["on"] in items}
                has = lambda it: any(r.get("key") == ad.get("key") for r in it["prefixes"] + it["suffixes"])
                seen, todo, ns, erase = set(), [o["to"] for o in s["outcomes"] if o["to"] in items and o["class"] != "again"], set(), {}
                while todo:
                    c = todo.pop()
                    if c in seen or not has(items[c]):
                        continue
                    seen.add(c)
                    x = st_on.get(c)
                    if x is None:
                        continue
                    if x["action"]["kind"] == "remove_crafted":
                        ns.add(items[c]["n"])
                        continue
                    for o in x["outcomes"]:
                        if o["to"] in items and o["class"] != "again":
                            if has(items[o["to"]]):
                                todo.append(o["to"])
                            elif o["class"] != "rebuy":
                                erase[items[c]["n"]] = W.step_name(x)
                if ns:
                    ns = sorted(ns)
                    note = W.V["block"]["removed"].replace("{n}", ", ".join(map(str, ns[:-1])) + (" " + W.V["op"]["or"] + " " if len(ns) > 1 else "") + str(ns[-1]))
                    for n_, nm in sorted(erase.items()):
                        note += W.V["block"]["erased"].replace("{act}", nm).replace("{n}", str(n_))
                    s["notes"].append(note)
                    # R11 reader 2026-11-30: a placeholder craft says on the board that it is not the finishing mod
                    if s.get("title") and W.V["block"]["temp_title"].split("{")[0] not in s["title"]:
                        s["title"] += " — " + W.V["block"]["temp_title"].replace("{n}", ", ".join(map(str, ns)))
        fin = s.get("finish") or {}
        if s["action"]["kind"] == "finish" and fin.get("chance_exact") is False:
            # quality from catalysts rises by a fixed amount per use: no chance per use; one row "after about N uses" (the plan's mean)
            done = [o for o in s["outcomes"] if o["class"] != "again"]
            if len(done) == 1:
                n = 1.0 / done[0]["chance"] if done[0]["chance"] > 0 else 0.0
                done[0]["chance"] = 1.0
                done[0]["words"] = W.V["op"]["finish_after"].replace("{n}", f"{n:.1f}".replace(".", ",")) + (" " + done[0]["words"] if done[0]["words"] else "")
                s["outcomes"] = done
    for it in board["items"]:
        it["note"] = ""  # rule 1 (owner 2026-11-25): no line beside the item that describes it
    # returns into each item: the steps (other than its own) with a back/rebuy/again-free row into it
    # "← 2, 5": every step (other than the card's own) with a row into the card, by number, whatever the row's class: what a reader
    # counts (agent 8, C1: "← 3 карточек" counted only the returns)
    into = defaultdict(set)
    for s in board["steps"]:
        if s["on"] not in items:
            continue
        for o in s["outcomes"]:
            if o["to"] in items and o["class"] != "again" and o["to"] != s["on"]:
                into[o["to"]].add(s["id"])
        # L(2) (dispatcher 2026-11-25): also a step whose folded row leads here (directly or after actions on items without a card)
        for r in (s.get("folded") or {}).get("rows") or []:
            for k in [r.get("to")] + list((r.get("exits") or {}).keys()):
                if k in items and k != s["on"]:
                    into[k].add(s["id"])
    n_of_step = {x["id"]: items[x["on"]]["n"] for x in board["steps"] if x["on"] in items}
    for it in board["items"]:
        st_ = sorted(into[it["id"]], key=lambda x: n_of_step[x])
        ns = [n_of_step[x] for x in st_]
        it["returns_from"] = {"count": len(st_), "steps": st_, "ns": ns,
                              "words": ("← " + ", ".join(map(str, ns[:6])) + (" " + W.V["fold"]["dest_more"].replace("{n}", str(len(ns) - 6)).replace("{w}", _plural(len(ns) - 6, W.V["fold"]["from_more_forms"])) if len(ns) > 6 else "")) if ns else ""}
    for s in board["steps"]:  # H (dispatcher 2026-11-25): one rule for the rows of every step: likeliest first; "…" stays last
        s["outcomes"].sort(key=lambda o: -o["chance"])
    _fold_captions(board, items)
    # a look at the bought listing rolls nothing: its rows say what is on the item ("на нём"), never "выпало"
    for s in board["steps"]:
        if (items.get(s["on"]) or {}).get("purchase"):
            for o in list(s["outcomes"]) + list((s.get("folded") or {}).get("rows") or []) + list((s.get("folded") or {}).get("lines") or []):
                if o.get("words"):
                    o["words"] = o["words"].replace(W.V["op"]["reroll_none"], W.V["op"]["look_none"]).replace(W.V["op"]["reroll_got"] + " ", W.V["op"]["look_got"] + " ")
    _lumped_wanted(board, items)
    _say_tags(board, items)
    _cannot_touch(board, items)
    _summary(board)
    _layout(board)
    return board


def _lumped_wanted(board, items):
    """Coordinator 14:00 (R24 second reader): a reroll's "ничего нужного не выпало" row that also lumps landings holding a wanted mod in a
    shape the plan does not keep says so, with the likeliest such mod as the example; the Unveil at no price says where it is free."""
    none_ = W.V["op"]["reroll_none"]
    for s in board["steps"]:
        if (s["action"].get("game_name") or "").startswith("Unveil") and not s["action"].get("price_each_chaos"):
            s["title"] += " " + W.V["op"]["unveil_free"]
        for o in s["outcomes"]:
            if none_ not in (o.get("words") or ""):
                continue
            ex = None
            held_ = {r["text"] for r in ((items.get(s["on"]) or {}).get("prefixes") or []) + ((items.get(s["on"]) or {}).get("suffixes") or []) if not r.get("any")}
            held_ |= {x["text"] for c in o.get("change") or [] for x in (c.get("always") or []) + (c.get("keeps") or [])}
            held_ |= {x["text"] for ch in o.get("alt_changes") or [] for c in ch for x in (c.get("always") or []) + (c.get("keeps") or [])}
            tk = {r["key"].split("|tag=")[0]: r for r in board["target"]["prefixes"] + board["target"]["suffixes"] if not r.get("any") and r.get("key")}
            for v in o.get("views") or []:  # the concrete landings the row stands for (by key): a wanted mod at tier among them
                for k in (v.get("prefix") or []) + (v.get("suffix") or []):
                    k0 = k.split("|tag=")[0]
                    parts = k0.split("|")
                    if len(parts) >= 4 and parts[1] != "any mod" and parts[2] not in ("", "below") and parts[3] not in ("fractured",) and not s.get("always_text_" + parts[1]):
                        if parts[1] in held_ or any(a.get("text") == parts[1] for a in s.get("always") or []):
                            continue
                        if k0 in tk or any(t["text"] == parts[1] for t in tk.values()):
                            ex = ex or {"text": parts[1], "tier": {"tag": parts[2]}, "any": False, "side": k0.split("|")[0], "key": k0}
            for ch in o.get("alt_changes") or []:
                for c in ch:
                    if c.get("op") == "reroll":
                        g = [r for r in c.get("got") or [] if r["text"] not in held_ and r.get("wanted") and not r.get("any") and (r.get("tier") or {}).get("tag") not in ("below", "")]
                        if g:
                            ex = ex or g[0]
            if ex is not None:
                o["words"] = o["words"].replace(none_, none_ + W.V["op"]["lumped_wanted"].replace("{m}", W.row_name(dict(ex, source=None))), 1)


def _say_tags(board, items):
    """Attack-tag rule (2026-11-30, R14 root reader 4): a random mod's tag the landing card draws ("рандомный суффикс (атака)",
    "(не атака)") is a feature the plan forks on, so every row that leads to that card says it in the card's own words."""
    for s in board["steps"]:
        rows = list(s["outcomes"]) + list((s.get("folded") or {}).get("rows") or [])
        for o in rows:
            d_ = items.get(o.get("to"))
            if not d_ or o.get("to") == s["on"] or not o.get("words"):
                continue
            names = [W.row_name(r) for r in d_["prefixes"] + d_["suffixes"] if r.get("any") and r["text"] == "any mod" and r.get("tag")]
            have = o["words"]
            miss = []
            for nm in names:
                if have.count(nm) + miss.count(nm) < names.count(nm):
                    miss.append(nm)
            if miss:
                o["words"] += " · " + ", ".join(miss)


def _new_parts(cap, words):
    """a caption's parts the row's words do not say already (a reroll row counts its random mods itself)"""
    have = {p.strip() for p in re.split(r", | · |: ", words or "")}
    return ", ".join(p for p in (cap or "").split(", ") if p and p not in have)


def _view_item(v):
    """one concrete item of a row's `views` as a card-like dict (for _count_caption)"""
    def row(k):
        side, text, tier, src = (k.split("|tag=")[0].split("|") + ["", "", "", ""])[:4]
        r = {"side": side, "text": text, "any": text.startswith("any mod"), "source": src or None, "wanted": tier not in ("", "below") or None,
             "tier": {"tag": tier}, "key": k}
        if "|tag=" in k:
            r["tag"] = k.split("|tag=")[1]
        return r
    return {"prefixes": [row(k) for k in v.get("prefix") or []], "suffixes": [row(k) for k in v.get("suffix") or []]}


def _fold_captions(board, items):
    """Rows of one step (drawn or folded into the step window) that read alike yet lead to different places are told apart by what their
    item holds by count per side (_count_caption; the merge rule keeps cards apart by their random counts): a folded row by the card it
    lands on, else by its own item (its one view); a drawn row that already says a count keeps its words."""
    for s in board["steps"]:
        rows = []
        for o in s["outcomes"]:
            if o["to"] in items:
                rows.append((o, items[o["to"]], o["to"], False))
        for i, r in enumerate((s.get("folded") or {}).get("rows") or []):
            if r.get("to") in items:
                rows.append((r, items[r["to"]], r["to"], True))
            elif r.get("views"):
                rows.append((r, [_view_item(v) for v in r["views"]], f"folded{i}", True))
        byw = defaultdict(list)
        for x in rows:
            byw[x[0].get("words") or ""].append(x)
        for wds, xs in byw.items():
            if len(xs) < 2 or len({x[2] for x in xs}) < 2 or not any(x[3] for x in xs):
                continue
            def one(c):
                return c if isinstance(c, dict) else c[0]
            for x in xs:
                others = [one(y[1]) for y in xs if y[2] != x[2]]
                # a folded row of several items: its caption only when every item of it reads the same
                caps_ = {_count_caption(v, others, concrete=isinstance(x[1], list)) for v in (x[1] if isinstance(x[1], list) else [x[1]])}
                cap = caps_.pop() if len(caps_) == 1 else ""
                vs_ = x[1] if isinstance(x[1], list) else [x[1]]
                if not cap and all(any(r.get("tag") for r in v["prefixes"] + v["suffixes"]) for v in vs_) \
                        and any(not any(r.get("tag") for r in o["prefixes"] + o["suffixes"]) for o in others):
                    cap = W.V["op"]["tagged_junk"]  # its items differ in which tag, all carry one; the others carry none
                cap = _new_parts(cap, wds)
                if cap:
                    x[0]["words"] = (wds + (", " if " · " in wds else " · ") if wds else "") + cap


SUMMARY_SHARE = 0.95  # the summary card lists the dearest steps until this share of the craft's cost, at most SUMMARY_ROWS rows
SUMMARY_ROWS = 8


def _buy_words(name, board):
    """the price key of the bought item (main's English: "Paua Amulet, item level 84, fractured +#% to Lightning Resistance (any tier)")
    in the board's words: the card head's base and rarity, "уровень предмета 84" ("85 или выше" for a range up to 100), the influence,
    "с расколотым модом <the mod's text> (любой тир)" (coordinator 2026-11-30)"""
    parts = [p.strip() for p in name.split(",")]
    base = re.sub(r"\s*\[[^\]]*\]$", "", parts[0])  # an internal base id in brackets never reaches the board
    rar = next((p for p in parts if p.lower() in ("normal", "magic", "rare")), None)
    if rar is None:
        st = next((it for it in board["items"] if it.get("start")), None) or (board["items"][0] if board["items"] else {})
        rar = st.get("rarity") or ""
    out = [base, rar.capitalize()] if rar else [base]
    for p in parts[1:]:
        m_ = re.fullmatch(r"item level (\d+)(?:-(\d+))?", p)
        if m_:
            out.append(W.V["buy_ilvl"] + " " + (m_.group(1) + " " + W.V["summary"]["or_higher"] if m_.group(2) else m_.group(1)))
            continue
        m_ = re.fullmatch(r"(\w+) influence", p)
        if m_:
            out.append(m_.group(1))
            continue
        m_ = re.fullmatch(r"fractured (.+?)( \(any tier\))?", p)
        if m_:
            out.append(W.V["summary"]["with_fractured"].replace("{t}", m_.group(1)) + (" (" + W.V["summary"]["any_tier"] + ")" if m_.group(2) else ""))
            continue
        if p.lower() in ("normal", "magic", "rare"):
            continue
        out.append(p)
    st = next((it for it in board["items"] if it.get("start")), None) or (board["items"][0] if board["items"] else {})
    imps = [r["text"] for r in st.get("implicits") or [] if r.get("text")]
    if imps:  # the base's implicit tells bases of one name apart (R09: three Two-Toned Boots)
        out.append(W.V["summary"]["implicit"] + " " + " / ".join(imps))
    return " · ".join(out)


RANDOM_REMOVE = {"annul", "beast_swap", "veiled_chaos", "veiled_exalt"}


def _cannot_touch(board, items):
    """Coordinator 2026-11-30 (board faults traced: plans right, words thin): (1) a step that removes a mod at random names on its line
    (when short) and in its window the wanted or named mods of its card it cannot remove: fractured, or protected by a metamod on the
    card; (3) a reroll that drops a bench lock says so, with the step that sets it again."""
    lock_steps = defaultdict(list)
    for s in board["steps"]:
        ad = s["action"].get("adds")
        if s["action"].get("kind") == "bench" and ad and ad.get("source") == "metamod":
            lock_steps[ad["text"]].append(s["n"])
    for s in board["steps"]:
        it = items.get(s["on"])
        if not it:
            continue
        rows = [r for r in it["prefixes"] + it["suffixes"] if not r.get("any")]
        metas = [r for r in rows if r.get("source") == "metamod"]
        kind = s["action"].get("kind")
        if kind in RANDOM_REMOVE:
            removed = {c["row"]["text"] for o in s["outcomes"] for c in o.get("change") or [] if c.get("op") == "remove" and c.get("row")}
            removed |= {c["row"]["text"] for r in (s.get("folded") or {}).get("rows", []) for c in r.get("change") or [] if c.get("op") == "remove" and c.get("row")}
            safe = []
            m_side = re.search(r"Remove (Prefix|Suffix)", s["action"].get("label") or "")
            rm_side = m_side.group(1).lower() if m_side else None  # a side swap removes on one side only
            for r in rows:
                if r["text"] in removed or r.get("source") == "metamod" or (rm_side and r.get("side") != rm_side):
                    continue
                if r.get("source") == "fractured":
                    safe.append(W.row_name(dict(r, source=None)) + " (" + W.V["source"]["fractured"] + ")")
                elif (r.get("wanted") or r.get("source") == "crafted") and metas:  # only what a metamod on the card protects is said (a
                    # mod no drawn or folded row removes may still go in an outcome the board lumps; never claimed untouchable then)
                    safe.append(W.row_name(r) + " (" + W.V["op"]["protected"].replace("{m}", metas[0]["text"]) + ")")
            if safe:
                line = W.V["op"]["cannot_touch"] + ": " + ", ".join(safe)
                s.setdefault("notes", []).append(line)
                if len(safe) <= 2:
                    s["title"] += " — " + line
        if any("Cannot roll" in m["text"] for m in metas) and re.search(r"Remove (Prefix|Suffix)", s["action"].get("label") or "") and "Beastcraft" in (s["action"].get("game_name") or s["action"].get("label") or s.get("title") or ""):
            # (4) coordinator 13:15 (R14 reader 5, card 57 vs 8/21/22): Annulment respects "Cannot roll Attack Modifiers", the beast swap does
            # not (handoff-board-faults.md 1); a beast step on a card with a metamod says so where it removes a wanted mod
            gone_w = [c["row"] for o in list(s["outcomes"]) + list((s.get("folded") or {}).get("rows") or []) for c in o.get("change") or [] if c.get("op") == "remove" and c.get("row") and c["row"].get("wanted") and not c["row"].get("any")]
            if gone_w:
                line = W.V["op"]["beast_ignores_meta"]
                s.setdefault("notes", []).append(line)
                s["title"] += " — " + line
        # coordinator 13:40 (R20 lock trace, PLAN RIGHT): what a side lock buys, and why the bench lock where a Matron is cheaper
        lock_ = next((m_ for m_ in metas if re.match(r"(Prefixes|Suffixes) Cannot Be Changed", m_["text"])), None)
        if lock_ and kind in REROLL_K:
            kept_ = "suffix" if lock_["text"].startswith("Suffixes") else "prefix"
            ns_ = lock_steps.get(lock_["text"]) or []
            line = W.V["op"]["lock_buys_" + kept_] + (" — " + W.V["op"]["lock_again"].replace("{n}", ", ".join(map(str, ns_))) if ns_ else "")
            s.setdefault("notes", []).append(line)
            s["title"] += " — " + line
            s["_lock_said"] = True
        ad_ = s["action"].get("adds") or {}
        m_lock = re.match(r"(Prefixes|Suffixes) Cannot Be Changed", ad_.get("text") or "")
        if m_lock and ad_.get("source") == "metamod":
            side_ = "suffix" if m_lock.group(1) == "Suffixes" else "prefix"
            open_ = sum(1 for r in it[side_ + "es"] if r["text"] in ("empty", "any mod or empty"))
            beast_ = "Beastcraft" in (s["action"].get("game_name") or s["action"].get("label") or s.get("title") or "") or "Matron" in (s.get("title") or "")
            if kind == "bench" and open_:
                s.setdefault("notes", []).append(W.V["op"]["lock_bench_why_" + side_])
            elif beast_ and not open_:
                s.setdefault("notes", []).append(W.V["op"]["lock_beast_why_" + side_])
        if kind in REROLL_K and metas and not s.get("_lock_said"):
            outs = [items[o["to"]] for o in s["outcomes"] if o["to"] in items and o["class"] != "again"]
            for m_ in metas:
                if outs and all(not any(r["text"] == m_["text"] for r in d["prefixes"] + d["suffixes"]) for d in outs):
                    ns_ = lock_steps.get(m_["text"]) or []
                    line = W.V["op"]["drops_lock"].replace("{m}", m_["text"]) + (" — " + W.V["op"]["lock_again"].replace("{n}", ", ".join(map(str, ns_))) if ns_ else "")
                    s.setdefault("notes", []).append(line)
                    s["title"] += " — " + line


def _cents(c):
    return f"{c:,.2f}".replace(",", " ").replace(".", ",") + " c"


def _summary(board):
    """Rule 3 (owner 2026-11-25): one card beside the goal with the whole craft's mean cost, the mean number of actions, and the steps
    (card number, the craft, uses a craft, cost a craft), the buy included, dearest first; what the craft spends on items without a card
    of their own is one row. The card shows the dearest rows up to 95% of the cost (8 at most) and one line for the rest; its window
    lists every row. Check I31: the rows sum to the board's mean and to the plan's mean number of actions."""
    rows = []
    fold_cost = fold_acts = 0.0
    _fold_names = Counter()
    for s in board["steps"]:
        acts = s["uses_per_craft"] + ((s.get("opens") or {}).get("uses_per_craft") or 0.0)
        op_ = s.get("opens")
        if op_:  # the buy and its opening orb: two rows, each used as often as it is (C, dispatcher 2026-11-25)
            rows.append({"n": None, "step": s["id"], "title": W.V["action"]["buy"], "uses": s["uses_per_craft"], "cost": s["cost_per_craft"] - op_["cost_per_craft"]})
            rows.append({"n": None, "step": s["id"], "title": op_["game_name"] or W.V["action"]["open"], "uses": op_["uses_per_craft"], "cost": op_["cost_per_craft"]})
        else:
            rows.append({"n": s["n"] if s["on"] is not None else None, "step": s["id"], "title": W.step_name(s), "uses": acts, "cost": s["cost_per_craft"]})
        f = s.get("folded") or {}
        fold_cost += f.get("cost_per_craft", 0.0)  # a step with no folded part folds no cost
        fold_acts += f.get("actions_per_craft") or 0.0
        for r_ in f.get("rows") or []:  # what the "…" rows do, by game name (R04/R06 readers: the summary's "…" line named nothing)
            for nm_, q_ in ((r_.get("acts_by") or {}).items() if r_.get("acts_by") else [(((r_.get("then") or {}).get("game_name")) or "", 1.0)]):
                if nm_:
                    _fold_names[nm_] += q_ * r_.get("chance", 0.0) * s["uses_per_craft"]
    if fold_cost >= 0.005 or fold_acts >= 0.005:
        nms_ = [k for k, _ in _fold_names.most_common(3)]
        rows.append({"n": None, "step": None, "title": W.V["summary"]["folded"] + ((": " + ", ".join(nms_)) if nms_ else ""), "uses": fold_acts, "cost": fold_cost, "folded": True})
    rows.sort(key=lambda r: (-r["cost"], -r["uses"]))
    total = sum(r["cost"] for r in rows) or 1.0
    shown, acc = 0, 0.0
    for r in rows:
        if shown >= SUMMARY_ROWS or (acc >= SUMMARY_SHARE * total and shown > 0):
            break
        acc += r["cost"]
        shown += 1
    rest = rows[shown:]
    # audit 113 (1): the summary's first lines: what is bought, at what price, the price's origin; what the goal asks of each mod
    sb = board.get("start_buy") or {}
    head = []
    if sb.get("name"):
        src0 = str(sb.get("source") or "")
        if sb.get("stand_in") or src0 in ("hand", "hand-set") or "stand" in src0:
            src = W.V["summary"]["price_ours"]
        elif src0.startswith("made with"):  # R20: the start is assembled (an Awakener's Orb and two bases): its price is their sum
            parts_ = src0.split(": ", 1)[1] if ": " in src0 else src0
            parts_ = re.sub(r"Rare with an? (\w+) mod", r"Rare с модом \1", parts_).replace("ilvl", W.V["buy_ilvl"])
            src = W.V["summary"]["price_made"] + "; " + W.V["summary"]["made_of"] + ": " + parts_
        else:
            m_l = re.search(r"(\d+) listings?", str(sb.get("source") or "") + " " + str(sb.get("taken_for") or ""))
            src = W.V["summary"]["price_market_n"].replace("{n}", m_l.group(1)) if m_l else W.V["summary"]["price_market"]
            if "another item" in str(sb.get("taken_for") or "") or "wider item" in str(sb.get("taken_for") or ""):
                src += W.V["summary"]["price_wider"]  # R08/R09: the market price of a wider search (any rarity, any base of the name)
        head.append(W.V["summary"]["buy_line"].replace("{name}", _buy_words(sb["name"], board)).replace("{c}", _cents(sb["chaos"])).replace("{src}", src))
    asks = []
    t = board["target"]
    for r in t["prefixes"] + t["suffixes"]:
        if not r.get("any"):
            tw = W.tier_word(r["tier"]) if r.get("tier") else ""
            nm = W.short(r["text"])
            if nm.startswith("one of "):
                if t.get("groups"):
                    continue  # said once, by its group ("хотя бы k из: …")
                nm = W.V["summary"]["one_of"] + " " + nm[len("one of "):]
            if r.get("source") == "fractured":
                word = W.V["summary"]["fractured_bought"]
            elif r.get("source") == "crafted":
                word = W.V["source"]["crafted"]
            elif (r.get("tier") or {}).get("tag") == "essence":
                word = W.V["source"]["essence"]
            else:
                word = tw or W.V["summary"]["any_tier"]
            asks.append(nm + " " + word)
    for g in t.get("groups") or []:
        _sh = [W.short(x["text"]) for x in g["rows"]]
        if len(set(_sh)) < len(_sh):  # members of one family told apart by their figures
            asks.append(W.V["summary"]["group"].replace("{k}", str(g.get("at_least", g.get("k", 1)))).replace("{list}", ", ".join(x["text"] for x in g["rows"])))
            continue
        asks.append(W.V["summary"]["group"].replace("{k}", str(g.get("at_least", g.get("k", 1)))).replace("{list}", ", ".join(W.short(x["text"]) + (" " + W.tier_word(x["tier"]) if x.get("tier") and W.tier_word(x["tier"]) else "") for x in g["rows"])))
    if asks:
        head.append(W.V["summary"]["asks"] + ": " + "; ".join(asks))
    if board.get("generated"):  # audit 114 (2): a generated target says so on its summary card
        head.insert(0, W.V["summary"]["generated"])
    if board.get("head_override"):  # the facts the coordinator states for a one-off board (the owner's helmet), word for word
        head = list(board["head_override"])
    board["summary"] = {"head": head, "divine_rate": board.get("divine_rate"), "mean": sum(r["cost"] for r in rows), "actions": sum(r["uses"] for r in rows), "rows": rows, "shown": shown,
                        "rest": {"count": len(rest), "uses": sum(r["uses"] for r in rest), "cost": sum(r["cost"] for r in rest),
                                 "words": W.V["summary"]["rest"].replace("{n}", str(len(rest)))} if rest else None}


WIDTH_PX = 4100  # the board's width limit in px at 100% (3 screens of 1440, less the margins)


def _card_px(it):
    rows = it.get("prefixes", []) + it.get("suffixes", []) + it.get("implicits", [])
    longest = max([len(it.get("base", "")) + 8] + [len(r.get("shown") or r.get("text", "")) for r in rows])
    return 6.45 * longest + 145  # measured on the rendered cards (44 characters: 427 px, 92: 736 px)


def _layout(board):
    """Spine one column (0); a branch (a tree child off the spine whose own subtree holds 2 or more steps) a column of its own; every other
    item the column of the step it hangs off. own_cards: per step at most 3 next destinations that hang off it."""
    items = {it["id"]: it for it in board["items"]}
    steps = {s["on"]: s for s in board["steps"]}
    buy = next(s for s in board["steps"] if s["on"] is None)
    # the spine: the model's main way from the start to the goal (build.py: net flow), as items
    by_id = {s["id"]: s for s in board["steps"]}
    spine = [by_id[sid]["on"] for sid in board["layout"]["spine"] if sid in by_id and by_id[sid]["on"] is not None]
    parent = {}
    order = ["buy"] + spine
    for it in [buy] + [steps[i] for i in spine if i in steps]:
        pass
    # tree: each item hangs off the first step (spine first, then by number) with a next/back row into it
    queue = [buy] + [steps[i] for i in spine if i in steps]
    placed = set(spine)
    k = 0
    while k < len(queue):
        s = queue[k]
        k += 1
        for o in sorted(s["outcomes"], key=lambda o: -o["chance"]):
            t = o["to"]
            if t in items and t not in placed:
                placed.add(t)
                parent[t] = s["id"]
                if t in steps:
                    queue.append(steps[t])
    for it in board["items"]:
        if it["id"] not in placed:
            parent[it["id"]] = None
    # each card hangs off the step that brings the most crafts into it (uses per craft x chance), when that keeps the tree a tree; the
    # first-reached step above is the fallback (so a card is drawn below the step most crafts come from, and its line runs down)
    on_of = {s["id"]: s["on"] for s in board["steps"]}

    def ancestors(i):
        seen = set()
        while i is not None and i not in seen:
            seen.add(i)
            p = parent.get(i)
            i = on_of.get(p) if p else None
        return seen
    for t in sorted(parent, key=lambda t: items[t]["n"]):
        if parent[t] is None:
            continue
        inflow = sorted(((s["uses_per_craft"] * sum(o["chance"] for o in s["outcomes"] if o["to"] == t), s["id"]) for s in board["steps"]
                         if s["on"] != t and any(o["to"] == t for o in s["outcomes"])), reverse=True)
        for _, sid in inflow:
            if sid == parent[t]:
                break
            if t not in ancestors(on_of[sid]):
                parent[t] = sid
                break

    def single(sid):
        """The step's every row (again aside) goes to one card: that card is drawn right under it, in its column."""
        st = by_id.get(sid)
        if not st:
            return None
        to = {o["to"] for o in st["outcomes"] if o["class"] != "again"}
        f = st.get("folded") or {}
        return next(iter(to)) if len(to) == 1 and not f.get("chance") and next(iter(to)) in items else None
    kids = defaultdict(list)
    for t, p in parent.items():
        kids[p].append(t)

    def size(t):
        return 1 + sum(size(c) for c in kids[steps[t]["id"]] if c in items) if t in steps else 1

    # a branch (a tree child off another column's step) gets a column of its own only when it continues for 2 or more steps and a craft
    # arrives at its head at least BRANCH_VISITS times on average; at most MAX_BRANCH_COLUMNS columns, the most visited first; every
    # other item stays in the column of the step it hangs off (its outcome rows name it by number)
    cand = []

    def walk(t):
        for ch in kids.get(steps[t]["id"], []) if t in steps else []:
            if ch in items:
                if size(ch) >= 2 and items[ch]["visits_per_craft"] >= BRANCH_VISITS and single(parent[ch]) != ch:
                    cand.append(ch)
                walk(ch)
    for t in kids.get("buy", []):
        walk(t)
    for i in spine:
        walk(i)
    own_col = set(sorted(cand, key=lambda x: (-items[x]["visits_per_craft"], items[x]["n"]))[:MAX_BRANCH_COLUMNS - 1])
    columns = {i: 0 for i in spine}
    col = [0]

    def place(t, c):
        columns[t] = c
        for ch in sorted(kids.get(steps[t]["id"], []) if t in steps else [], key=lambda x: items[x]["n"]):
            if ch in columns:
                continue
            if ch in own_col:
                col[0] += 1
                place(ch, col[0])
            else:
                place(ch, c)

    for t in kids.get("buy", []):
        if t not in columns:
            place(t, 0)
    for i in spine:
        for ch in sorted(kids.get(steps[i]["id"], []) if i in steps else [], key=lambda x: items[x]["n"]):
            if ch in columns:
                continue
            if ch in own_col:
                col[0] += 1
                place(ch, col[0])
            else:
                place(ch, 0)
    for it in board["items"]:
        columns.setdefault(it["id"], 0)
    # the spine column holds the spine only: the items left in it go to one side column right beside it (each below its step)
    side = [i for i, c in columns.items() if c == 0 and i not in spine]
    if side:
        for i in columns:
            if columns[i] > 0:
                columns[i] += 1
        for i in side:
            columns[i] = 1
    # height: a column far longer than the spine is split, its lower half in a column of its own beside it (each card then sits right
    # under the step it hangs off), while the board keeps at most MAX_COLUMNS columns (width <= 3 screens)
    rk = {it["id"]: it["rank"] for it in board["items"]}
    global _col_px
    _col_px = lambda cols, k: max([_card_px(items[i]) for i, c in cols.items() if c == k and i in items] or [0]) + 100
    for _ in range(MAX_COLUMNS):
        cnt = Counter(columns.values())
        if len(cnt) >= MAX_COLUMNS:
            break
        c, n = max(((c, n) for c, n in cnt.items() if c > 0), key=lambda x: x[1], default=(None, 0))
        if c is None or n <= max(len(spine), 4) + 2:
            break
        # width: a column is as wide as its widest card (about 6.5 px per character of its longest line, plus the card's frame); a split
        # that would take the board past WIDTH_PX is not made
        if sum(_col_px(columns, k) for k in cnt) + _col_px(columns, c) > WIDTH_PX:
            break
        ids = sorted((i for i in columns if columns[i] == c), key=lambda i: rk[i])
        for i in columns:
            if columns[i] > c:
                columns[i] += 1
        for i in ids[len(ids) // 2:]:
            columns[i] = c + 1
    # G1 (agent 19): the branch columns themselves may be wider than WIDTH_PX (long mod names, R20): the last column joins the side
    # column (1) until the board fits; its cards are then reached there as before (lines or number jumps)
    while True:
        cnt = Counter(columns.values())
        ks = sorted(cnt)
        if len(ks) <= 2 or sum(_col_px(columns, k) for k in ks) <= WIDTH_PX:
            break
        last = ks[-1]
        for i in columns:
            if columns[i] == last:
                columns[i] = 1
    # a card that is its step's only destination stays in that step's column, right under it (after any split above)
    tree_order = []
    q = [t for t in parent if parent[t] == "buy"] + list(spine)
    seen = set()
    while q:
        t = q.pop(0)
        if t in seen:
            continue
        seen.add(t)
        tree_order.append(t)
        if t in steps:
            q.extend(c for c in kids.get(steps[t]["id"], []) if c in items)
    for t in tree_order:
        p = parent.get(t)
        if p and single(p) == t and t not in spine and (columns[on_of[p]] != 0 or on_of[p] not in spine):
            columns[t] = columns[on_of[p]]
    own_cards = defaultdict(list)
    for t, p in parent.items():
        if p:
            own_cards[p].append(t)
    # the spine's next card is its step's own card first (its line runs straight down the spine), the others after it
    nxt = {by_id[a]["id"]: b for a, b in zip(board["layout"]["spine"][1:], spine[1:]) if a in by_id}
    for s in board["steps"]:
        for o in s["outcomes"]:
            o["own_card"] = False
        if s["id"] in nxt:
            own_cards[s["id"]] = [nxt[s["id"]]] + [t for t in own_cards.get(s["id"], []) if t != nxt[s["id"]]]
    for p in list(own_cards):
        st = by_id[p]
        ch = {o["to"]: o["chance"] for o in st["outcomes"]}
        head = [nxt[p]] if p in nxt else []
        own_cards[p] = (head + sorted([t for t in own_cards[p] if t not in head], key=lambda t: -ch.get(t, 0)))[:3]
        for o in st["outcomes"]:
            o["own_card"] = o["to"] in own_cards[p]
    order = {it["id"]: it["rank"] + (len(board["items"]) + 1 if columns[it["id"]] == 0 and it["id"] not in spine else 0) for it in board["items"]}
    prev = None
    for i in spine:  # the spine is read top to bottom in its own order, even where a step of it makes the item dearer to finish
        if prev is not None and order[i] <= prev:
            order[i] = prev + 0.5
        prev = order[i]
    # forward is down: a card comes after the card whose step it hangs off; a step's only destination comes right after it
    for t in tree_order:
        p = parent.get(t)
        if not p or t in spine or on_of.get(p) is None:
            continue
        a = order[on_of[p]]
        if single(p) == t:
            order[t] = a + 1e-3
        elif order[t] <= a:
            order[t] = a + 2e-3
    board["layout"] = {"spine": ["buy"] + [steps[i]["id"] for i in spine if i in steps], "rank": {it["id"]: it["rank"] for it in board["items"]},
                       "own_cards": dict(own_cards), "columns": columns, "parent": parent,
                       # the order of cards: by rank (forward = down), but the spine column holds the spine first, unbroken; the items
                       # left in it that are not on the spine come after it (reached by number)
                       "order": order}
