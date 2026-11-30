"""The invariants of a board (the scratch pipeline's SCHEMA.md, moved in #1818): `check(board)` lists each breach in words, `text_breaches(dump, board)`
the text dump's, `report(board)` the notes that are not breaches. An empty list is a board that holds them all."""

import json
from collections import Counter

from . import _merge as MR
from . import _words as W

VOCAB = W.V
REROLL = {e["kind"] for e in VOCAB["action_kinds"] if e.get("reroll")}
ADD_ONE = {"exalt", "augment", "veiled_exalt", "regal"}


def named(rows):
    return Counter(r["key"] for r in rows if not r["any"])


def check(board: dict) -> list[str]:
    bad = []
    items = {it["id"]: it for it in board["items"]}
    steps = {s["on"]: s for s in board["steps"]}
    # I1 chances sum to 1, every chance > 0
    for s in board["steps"]:
        tot = sum(o["chance"] for o in s["outcomes"]) + ((s.get("folded") or {}).get("chance") or 0.0)
        if abs(tot - 1) > 1e-6:
            bad.append(f"I1 step {s['n']}: chances sum to {tot:.8f}")
        if any(o["chance"] <= 0 for o in s["outcomes"]):
            bad.append(f"I1 step {s['n']}: an outcome of chance 0")
    # I2 destinations drawn; every item but the goal has exactly one step
    for s in board["steps"]:
        for o in s["outcomes"]:
            if o["to"] not in ("goal", "buy") and o["to"] not in items:
                bad.append(f"I2 step {s['n']}: destination {o['to']} not drawn")
    for it in board["items"]:
        if it["id"] not in steps:
            bad.append(f"I2 item {it['n']}: no step")
    if len(steps) != len(board["steps"]) or None not in steps:
        bad.append("I2 an item with two steps")
    # I3 identity: two drawn items with equal rows must differ in their action
    seen = {}
    for it in board["items"]:
        if it["kind"] == "buy":
            continue
        key = (tuple(sorted(r["key"] for r in it["prefixes"] + it["suffixes"])), tuple(r["key"] for r in it["offer"]), it["imprints"], tuple(it.get("imprint_of") or ()), it["rarity"])
        act = steps[it["id"]]["action"]["label"] if it["id"] in steps else None
        if (key, act) in seen:
            bad.append(f"I3 items {seen[(key, act)]} and {it['n']} look the same and take the same action")
        seen[(key, act)] = it["n"]
    # I4 change consistency: again goes to itself and says nothing; other outcomes say something
    for s in board["steps"]:
        for o in s["outcomes"]:
            if o["class"] == "again" and (o["to"] != s["on"] or any(c["op"] != "reroll" for c in o["change"])):
                bad.append(f"I4 step {s['n']}: an 'again' outcome that moves or changes")
            if o["class"] != "again" and not o["change"] and not o.get("merged"):
                bad.append(f"I4 step {s['n']}: a {o['class']} outcome with no change")
            if o["class"] != "again" and o["to"] == s["on"]:
                bad.append(f"I4 step {s['n']}: an outcome to its own item that is not 'again'")
    # I5 legality per action kind
    for s in board["steps"]:
        kind = s["action"]["kind"]
        if s["on"] is None:
            continue
        on = items[s["on"]]
        on_named = named(on["prefixes"] + on["suffixes"])
        for o in s["outcomes"]:
            if o["class"] in ("again", "rebuy") or o.get("merged"):
                continue
            ops = Counter(c["op"] for c in o["change"])
            rem = [c for c in o["change"] if c["op"] == "remove"]
            add = [c for c in o["change"] if c["op"] == "add"]
            if kind == "annul":
                n = sum(c["count"] for c in rem)
                if n != 1 or add or any(c["row"]["source"] == "fractured" for c in rem):
                    bad.append(f"I5 step {s['n']} annul: {dict(ops)} (must remove exactly one row that is not fractured)")
                for c in rem:
                    if not c["row"]["any"] and on_named[c["row"]["key"]] == 0:
                        bad.append(f"I5 step {s['n']} annul removes a row its item lacks: {c['row']['text']}")
            elif kind == "veiled_exalt":  # 3.29: a Veiled Exalted Orb removes a random mod and adds a veiled one (the board's rows may merge a held veiled mod)
                if not any(c["row"] and c["row"].get("source") == "veiled" for c in add):
                    bad.append(f"I5 step {s['n']} veiled_exalt: adds no veiled mod")
            elif kind in ADD_ONE:
                n = sum(c["count"] for c in add) + ops["upgrade"] * 0
                if rem or n != 1:
                    bad.append(f"I5 step {s['n']} {kind}: {[(c['op'], c['row']['text'] if c['row'] else '', c['count']) for c in o['change']]} (must add one row)")
            elif kind == "bench":
                if not s["action"].get("adds") or not any(c["row"] and c["row"]["key"] == s["action"]["adds"]["key"] for c in add):
                    bad.append(f"I5 step {s['n']} bench: the outcome does not add the crafted row")
            elif kind == "remove_crafted":
                if add or any(c["row"]["source"] not in ("crafted", "metamod") for c in rem):
                    bad.append(f"I5 step {s['n']} remove_crafted: {[(c['op'], c['row']['text']) for c in o['change'] if c['row']]}")
            elif kind in REROLL:
                if len(o["change"]) != 1 or o["change"][0]["op"] != "reroll":
                    bad.append(f"I5 step {s['n']} {kind}: not one reroll op")
                else:
                    kept = {r["key"] for r in o["change"][0]["keeps"]}
                    frac = {r["key"] for r in on["prefixes"] + on["suffixes"] if r["source"] == "fractured"}
                    if not frac <= kept:
                        bad.append(f"I5 step {s['n']} {kind}: a fractured row not kept")
            elif kind == "unveil":
                if "unveil" not in ops:
                    bad.append(f"I5 step {s['n']} unveil: no offer")
            elif kind == "pick":
                if "pick" not in ops:
                    bad.append(f"I5 step {s['n']} pick: nothing picked {dict(ops)}")
    # I6 every drawn item reaches the goal through drawn outcomes
    good = set()
    changed = True
    while changed:
        changed = False
        for s in board["steps"]:
            if s["on"] in good:
                continue
            if any(o["to"] == "goal" or (o["to"] in good and o["to"] != s["on"]) for o in s["outcomes"]):
                good.add(s["on"])
                changed = True
    for it in board["items"]:
        if it["id"] not in good:
            bad.append(f"I6 item {it['n']} does not reach the goal through drawn outcomes")
    # I11 the step window lists every folded outcome: its rows sum to the folded chance (so with the drawn rows to 100%), each with its
    # words and where it comes back to the board
    for s in board["steps"]:
        f = s.get("folded") or {}
        if f.get("chance"):
            rows = f.get("rows") or []
            if not rows or abs(sum(r["chance"] for r in rows) - f["chance"]) > 1e-6:
                bad.append(f"I11 step {s['n']}: window rows sum to {sum(r['chance'] for r in rows):.6f} vs folded {f['chance']:.6f}")
            if any(not r.get("words") or not r.get("exit_words") for r in rows):
                bad.append(f"I11 step {s['n']}: a window row without words or its way back")
    # I13 a folded outcome that lands on a drawn card or the finish says that place, never "дальше обычно" (it is folded by the row cap)
    for s in board["steps"]:
        for r in (s.get("folded") or {}).get("rows") or []:
            if (r.get("to") == "goal" or r.get("to") in items) and W.V["fold"]["back_most"] in (r.get("exit_words") or ""):
                bad.append(f"I13 step {s['n']}: folded row landing on {r.get('to')} says '{r.get('exit_words')}'")
    # I12 every new base bought is shown: buy uses - 1 = the drawn rebuy rows' flow + the rebuy the folded lines name
    buy = next((s for s in board["steps"] if s["on"] is None), None)
    if buy:
        shown = 0.0
        for s in board["steps"]:
            shown += s["uses_per_craft"] * sum(o["chance"] for o in s["outcomes"] if o["class"] == "rebuy" or o["to"] not in items and o["to"] != "goal")
            shown += s["uses_per_craft"] * sum(o.get("twin_rebuy") or 0.0 for o in s["outcomes"])  # joined twins' own rebuys
            for ln in (s.get("folded") or {}).get("lines") or []:
                if ln.get("rebuy") and "✗" in ln["words"]:
                    shown += s["uses_per_craft"] * ln["rebuy"]
        if abs((buy["uses_per_craft"] - 1) - shown) > max(0.002, 0.01 * (buy["uses_per_craft"] - 1)):
            bad.append(f"I12 bases bought {buy['uses_per_craft']:.3f} per craft, rebuys shown {shown:.3f}")
    # I7 costs add up
    tot = sum(s["cost_per_craft"] + (s.get("folded") or {}).get("cost_per_craft", 0.0) for s in board["steps"])
    if abs(tot - board["mean_chaos"]) > 0.005 * board["mean_chaos"]:
        bad.append(f"I7 shown + folded = {tot:.2f} vs mean {board['mean_chaos']:.2f}")
    page = board["stats"].get("page_mean")  # the mods' chain only (the finish steps are not in it)
    mods = tot - sum(s["cost_per_craft"] for s in board["steps"] if s.get("finish"))
    if page and abs(mods - page) > 0.005 * page:
        bad.append(f"I7 board mods {mods:.2f} vs the page's mods mean {page:.2f}")
    # I14 the board's total is the plan's whole mean: start, mods and every finish step (catalysts, Blessed Orbs)
    whole = board["stats"].get("plan_mean")
    if whole is None:
        bad.append("I14 no plan_mean in stats")
    elif abs(tot - whole) > 0.005 * whole:
        bad.append(f"I14 board total {tot:.2f} vs the plan's whole mean {whole:.2f}")
    # I8 folded share (reported, not fatal)
    # I9 proof
    if board["proof"]["status"] not in ("proved", "best_found"):
        bad.append("I9 proof status")
    # numbers stable and unique
    for s in board["steps"]:  # equal words to other destinations in one step
        seen_w = {}
        for o in s["outcomes"]:
            if o["words"] in seen_w and seen_w[o["words"]] != o["to"]:
                bad.append(f"W1 step {s['n']}: two rows read the same: {o['words']}")
            seen_w[o["words"]] = o["to"]
        # W2: at most 6 rows, besides the rows no cap folds (K: >= 5%; L: onto a card nearer the goal, the goal, a card's only or main way in)
        _held = lambda it: sum(1 for r in it["prefixes"] + it["suffixes"] if r.get("wanted") and not r["any"] and (r.get("tier") or {}).get("tag") != "below")
        main_ = [o for o in s["outcomes"] if o["class"] != "again"]
        prot = [o for o in main_ if o["chance"] >= 0.05 - 1e-9 or o["to"] == "goal" or (o["to"] in items and (items[o["to"]].get("finish_card")
                or _held(items[o["to"]]) > (_held(items[s["on"]]) if s["on"] in items else 0)
                or sum(1 for s2 in board["steps"] for o2 in s2["outcomes"] if o2["to"] == o["to"] and o2["to"] != s2["on"]) == 1
                or _top_into(board).get(o["to"]) == s["id"])) or o["to"] in items]  # 2026-11-30: a row onto a drawn card is never folded
        if len(main_) > 6 and len(main_) - len(prot) > max(0, 5 - len(prot)) + 1:
            bad.append(f"W2 step {s['n']}: more than 6 rows")
    # R1 every card but the first is reached by a row of another card's step (a card no row names cannot be followed)
    inc = Counter(o["to"] for s in board["steps"] for o in s["outcomes"] if o["to"] in items and o["to"] != s["on"])
    for it in board["items"]:
        if it["n"] != 1 and it["kind"] not in ("buy", "goal") and not inc[it["id"]]:
            bad.append(f"R1 card {it['n']} is reached by no row")
    ns = [it["n"] for it in board["items"]]
    if ns != list(range(1, len(ns) + 1)):
        bad.append("D1 numbers are not 1..N in order")
    # agent 7 (NOTES 10): the round-5 guesses removed by rule
    import re
    tgt = {W.short(r["text"]) for r in board["target"]["prefixes"] + board["target"]["suffixes"] if not r["any"]}
    for it in board["items"]:  # I15b a target mod is never drawn "не нужен"
        for r in it["prefixes"] + it["suffixes"]:
            if r.get("named") and W.short(r["named"]) in tgt:
                bad.append(f"I15 card {it['n']}: target mod '{r['named']}' drawn as not needed")
    for s in board["steps"]:
        tgt = {W.short(r["text"]) for r in board["target"]["prefixes"] + board["target"]["suffixes"] if not r["any"]}
        al = {W.short(r["text"]) for r in s.get("always") or [] if not r.get("wanted")} - tgt
        for o in s["outcomes"]:
            # I15 a card a step lands on names the mod the step's title says it always gives (by its name, or the target's row)
            it = items.get(o["to"])
            # (rule 1, owner 2026-11-25: only where every way into the card gives it; else the row is "рандомный", never "X или …")
            gives_all = it and all({W.short(r["text"]) for r in s2.get("always") or []} >= al for s2 in board["steps"] if s2["on"] != it["id"]
                                   and any(o2.get("to") == it["id"] for o2 in s2["outcomes"] + ((s2.get("folded") or {}).get("rows") or [])))
            if al and it and gives_all and it.get("kind") not in ("buy",) and not it.get("finish_card"):
                names = {W.short(r.get("named") or r["text"]) for r in it["prefixes"] + it["suffixes"]}
                for a in al - names:
                    bad.append(f"I15 step {s['n']}: lands on card {it['n']} that does not name '{a}' its title says it always gives")
            # I16 no "или другое": a row cut to "или ещё N" carries the whole list (N + 2 entries), and its percents sum to the row's
            w = o.get("words") or ""
            if "или другое" in w:
                bad.append(f"I16 step {s['n']}: a row says 'или другое'")
            m = re.search(r"или ещё (\d+) исход", w)
            al_ = o.get("alt_list") or []
            n_al = sum(a.get("tail", 1) for a in al_)
            if (m or "которого нет в других строках" in w) and (not al_ or abs(sum(a["chance"] for a in al_) - o["chance"]) > 1e-6 or (m and n_al != int(m.group(1)) + 2)):
                bad.append(f"I16 step {s['n']}: a cut row without its whole list")
            if "которого нет в других строках" in w and sum(1 for o2 in s["outcomes"] if o2.get("alt_list")) != 1:
                bad.append(f"I16 step {s['n']}: two rows each say they are the rest")
            # I17 an 'again' row of a reroll says what was rolled
            if o["class"] == "again" and o.get("change") and not w:
                bad.append(f"I17 step {s['n']}: a reroll's 'again' row says nothing")
        # I19 a folded row that looks like a drawn row of the same step (the same change but for the mod's text, as likely within 15%)
        def shp(ch):
            return tuple(sorted((c["op"], (c.get("row") or {}).get("side") or "", ((c.get("row") or {}).get("tier") or {}).get("tag") or "", bool((c.get("row") or {}).get("wanted")),
                                 (c.get("row") or {}).get("source") or "", bool((c.get("row") or {}).get("any")),
                                 tuple(sorted((g["side"], g["tier"]["tag"], g.get("source") or "") for g in c.get("got") or [])),
                                 json.dumps(c.get("junk"), sort_keys=True)) for c in ch or []))
        drawn_rows = [o for o in s["outcomes"] if o["class"] in ("next", "back", "goal") and o.get("change") and not o.get("merged")]
        for r in (s.get("folded") or {}).get("rows", []):
            if r.get("to") in items or r.get("to") == "goal" or r.get("twin_of"):
                continue  # folded only by the six-row cap (it lands on a drawn card), or a look-alike its drawn twin names (agent 8, B)
            _pl = lambda ch: json.dumps([{k: v for k, v in c.items() if k not in ("junk_zero", "like_card", "junk_or", "like_rows")} for c in ch or []], sort_keys=True)  # word-only keys
            if any(shp(r["change"]) == shp(o["change"]) and _pl(r["change"]) != _pl(o["change"])
                   and abs(r["chance"] - o["chance"]) <= 0.15 * o["chance"] for o in drawn_rows):
                bad.append(f"I19 step {s['n']}: a folded row of {r['chance']:.2%} looks like a drawn row")
        # I20 a folded row never reads like a drawn row of the same step that goes elsewhere
        dw = {o.get("words") for o in s["outcomes"] if o.get("words")}
        for r in (s.get("folded") or {}).get("rows", []):
            if r.get("words") and r["words"] in dw and r.get("to") not in {o["to"] for o in s["outcomes"] if o.get("words") == r["words"]}:
                bad.append(f"I20 step {s['n']}: a folded row reads like a drawn row: {r['words']}")
        # I18 a row a use takes 20% or more of the time lands on a drawn card, the goal, the buy or 'again' (never folded)
        for r in (s.get("folded") or {}).get("rows", []):
            if r["chance"] >= 0.20 - 1e-9:  # kept strict (2026-11-30): a player meets a merged row as often as its sum
                # a craft whose 20% rows alone need more than the card limit keeps its board within it and reports the count (plan-side, H61)
                if not (board.get("stats") or {}).get("big_row_needs"):
                    bad.append(f"I18 step {s['n']}: a folded row of {r['chance']:.1%}")
    # I22 no two folded rows of a step read the same (agent 8, C8 / H61: equal rows are one row naming each next action with its share)
    for s in board["steps"]:
        ws = [r.get("words") for r in (s.get("folded") or {}).get("rows", []) if r.get("words") and not r.get("to")]
        if len(ws) != len(set(ws)):
            bad.append(f"I22 step {s['n']}: two folded rows read the same")
    # I21 the card limit (dispatcher 2026-11-25): no board over 45 cards
    if len(board["items"]) > 45 and not (board.get("stats") or {}).get("main_path"):  # a main-path board (R17) draws what MAIN_PATH needs
        bad.append(f"I21 {len(board['items'])} cards (limit 45)")
    # I23 (agent 9, Y1) every row that gives the item's progress up (a rebuy, a row into a reroll card drawn before its
    # step's) says why: no free slot for a wanted mod, a wanted family taken below tier, or the plan's cost comparison
    whys = [VOCAB["op"][k].split("{")[0] for k in ("why_full", "why_family", "why_cost")]
    for s in board["steps"]:
        n_on = items[s["on"]]["n"] if s["on"] in items else 0
        for o in s["outcomes"]:
            d = items.get(o["to"])
            from . import _finish as _F  # E (dispatcher 2026-11-25): a row that gives nothing wanted up needs no reason
            # Q (dispatcher 2026-11-25): the cost comparison is no row's reason any more (the erasing step's window says it); a row that
            # gives progress up for a cause (no room, the group taken below tier) still names it, which finish's Y1 block guarantees
            if False and (o["class"] == "rebuy" or o["to"] == "buy" or (d is not None and d["kind"] == "reroll" and d["n"] < n_on and _F._gives_up(o, items, board))):
                if not any(w in (o.get("words") or "") for w in whys):
                    bad.append(f"I23 step {s['n']}: a row back to {d['n'] if d else o['to']} without its reason: {o.get('words')!r}")
    # I24 (agent 10, B1) a mod that satisfies a target requirement (a "one of" group member included) is never drawn "не нужен"
    t = board["target"]
    tgt_all = {r["text"] for r in t["prefixes"] + t["suffixes"] + [x for g in t.get("groups") or [] for x in g["rows"]] if not r.get("any")}
    for it in board["items"]:
        for r in it["prefixes"] + it["suffixes"]:
            if r.get("named") and r["named"] in tgt_all and not r.get("named_want"):
                bad.append(f"I24 card {it['n']}: target mod '{r['named']}' drawn as not needed")
    # I25 (agent 10, B2) a row into a card has ↩ if and only if it says "заново" (it gives the item's progress up); no ↘
    rs = VOCAB["dest"]["restart"]
    for s in board["steps"]:
        for o in s["outcomes"]:
            if o["class"] == "worse":
                bad.append(f"I25 step {s['n']}: a row still marked ↘")
            if o["to"] in items and o["class"] in ("next", "back") and (o["class"] == "back") != bool(o.get("restart")):
                bad.append(f"I25 step {s['n']}: row to {items[o['to']]['n']} is {o['class']} but says {o.get('words')!r}")
    for it in board["items"]:
        if it.get("note") and "хуже" in it["note"]:
            bad.append(f"I25 card {it['n']}: heading {it['note']!r}")
    bad += one_item_breaches(board)
    bad += disjoint_breaches(board)
    bad += lookalike_breaches(board)
    bad += start_breaches(board)
    bad += kjfi_breaches(board)
    bad += merge_breaches(board)
    return bad


def _top_into(board: dict) -> dict:
    """L(2): per card, the step that sends it most of its arrivals (its main way in; finish.py never folds that row)"""
    fl = {}
    for s2 in board["steps"]:
        for o2 in s2["outcomes"]:
            if o2["to"] != s2["on"] and o2["class"] != "again":
                d = fl.setdefault(o2["to"], {})
                d[s2["id"]] = d.get(s2["id"], 0.0) + o2["chance"] * s2["uses_per_craft"]
    return {k: max(v.items(), key=lambda kv: kv[1])[0] for k, v in fl.items() if v}


def merge_breaches(board: dict) -> list[str]:
    """THE merge rule (model/merge.py, dispatcher 2026-11-28).
    M1 every card's members (its views) look the same by the rule (with variant (a), the same but for their random counts), and a below-tier
       row is named only when the rule's pick named its key;
    M2 no two cards with the same look and the same action;
    M3 the visits of a look the plan treats with another action than its main one are reported and at most merge.SAME_LOOK_BOUND;
    M4 a card's chances are the visit-weighted means of its members' tables (build's basis) and sum to 100% (I1)."""
    bad = []
    mg = (board.get("stats") or {}).get("merge")
    if not mg:
        return ["M0: the board carries no stats.merge (built before the merge rule)"]
    cm = bool(mg.get("count_merge"))
    below = set(mg.get("below_named") or [])
    st_on = {s["on"]: s for s in board["steps"]}
    seen = {}
    for it in board["items"]:
        if it.get("kind") in ("buy", "goal") or it.get("finish_card"):
            continue
        vs = it.get("views") or []
        looks = {MR.view_look(v, with_counts=not cm) for v in vs}
        if len(looks) > 1:
            bad.append(f"M1 card {it['n']}: its members look different by the rule ({len(looks)} looks)")
        for v in vs:
            for sd in ("prefix", "suffix"):
                for k in v[sd]:
                    p = k.split("|")
                    if len(p) > 2 and p[2] == "below" and not p[1].startswith("any mod") and k not in below:
                        bad.append(f"M1 card {it['n']}: a below-tier row the rule does not name: {k}")
        st = st_on.get(it["id"])
        if not st:
            continue
        a = (st.get("action") or {}).get("label") or (st.get("action") or {}).get("game_name")
        lk = (a, it["rarity"], bool(it.get("unopened")), tuple(r["key"] for r in it.get("offer") or []), tuple(it.get("imprint_of") or ()),
              tuple(sorted(r["key"] for r in it["prefixes"])), tuple(sorted(r["key"] for r in it["suffixes"])))
        if lk in seen:
            bad.append(f"M2 cards {seen[lk]} and {it['n']}: the same look and the same action")
        seen.setdefault(lk, it["n"])
    # M5 LOOP: a card that stands for several items (stats.reroll_loop) is a full reroll's card, drawn as one item, its own rows "again"
    for it in board["items"]:
        if (it.get("loop_items") or 0) > 1:
            st = st_on.get(it["id"])
            if not st or st["action"]["kind"] not in REROLL or len(it.get("views") or []) != 1:
                bad.append(f"M5 card {it['n']}: a loop card that is not one item under a full reroll")
    share = mg.get("same_look_other_action")
    if share is None:
        bad.append("M3: same-look-other-action share not reported")
    elif share > mg.get("same_look_bound", MR.SAME_LOOK_BOUND) + 1e-12:
        bad.append(f"M3: {share:.3%} of visits share a look with another action (bound {mg.get('same_look_bound', MR.SAME_LOOK_BOUND):.1%})")
    if mg.get("chance_basis") != "visit-weighted mean":
        bad.append("M4: the cards' chances are not the visit-weighted means of their members")
    return bad


def kjfi_breaches(board: dict) -> list[str]:
    """dispatcher 2026-11-25: K no outcome above the fold line is folded (a row of FOLD_ROW of its step's uses), unless the card cap held
    it (stats.fold_line_needs); J a folded outcome comes back to one card with one mark from every step; I a row landing on one drawn card
    never says the catch-all; F2 a bench note names only removing steps reachable from it while the mod is on the item"""
    import re as _re
    bad = []
    items = {it["id"]: it for it in board["items"]}
    capped = (board.get("stats") or {}).get("fold_line_needs") or (board.get("stats") or {}).get("main_path")  # a main-path board folds by design
    marks = {}
    for s in board["steps"]:
        f = s.get("folded") or {}
        for r in f.get("rows") or []:
            if (r.get("max_part", r["chance"]) >= 0.05 - 1e-9 and not capped and not r.get("to") and "план берёт другое действие" not in (r.get("words") or "") and "план берёт другое действие" not in (r.get("words0") or "")
                    and not any(c.get("op") == "reveal" for c in r.get("change") or [])):  # S: a look-alike told apart on its row, not a card (I32)
                bad.append(f"K step {s['n']}: an outcome of {r['chance'] * 100:.1f}% is folded: {r.get('words', '')[:80]}")
            for mk, n in _re.findall(r"(→|↩|↶) (\d+)", r.get("exit_words") or ""):
                k = (r.get("words"), n)
                marks.setdefault(k, set()).add(mk)
        for o in s["outcomes"]:
            if o["to"] in items and "не как в строках выше" in (o.get("words") or "") and not (items[o["to"]].get("loop_items") or 0) > 1:  # a loop card's again row stands for many items
                bad.append(f"I step {s['n']}: a row to card {items[o['to']]['n']} says the catch-all")
    # V1 (coordinator 2026-11-30): no card draws more than one veiled row (an item holds at most one veiled placeholder)
    for it in board["items"]:
        nv = sum(1 for r in it["prefixes"] + it["suffixes"] if r.get("source") == "veiled" and not r.get("any"))
        if nv > 1:
            bad.append(f"V1 card {it['n']}: {nv} veiled rows")
    # I26b (owner 2026-11-25, coordinator 2026-11-30): one card = one rarity, the goal card included
    for it in board["items"] + [board["target"]]:
        if it.get("rarity") not in ("Normal", "Magic", "Rare") or it.get("rarity_any"):
            bad.append(f"I26b card {it.get('n') or 'goal'}: rarity {it.get('rarity')!r} {it.get('rarity_any') or ''}")
    # P1 (proof round 1): a below-tier row never carries the wanted tier's figure; a folded row's next craft is named as a step would be
    tgt = {r["text"] for r in board["target"]["prefixes"] + board["target"]["suffixes"] if not r.get("any")}
    for it in board["items"]:
        for r in it["prefixes"] + it["suffixes"]:
            if (r.get("tier") or {}).get("tag") == "below" and r["text"] in tgt and not (r.get("tier") or {}).get("rolled_words"):  # the asked tier rolled short keeps its tier's figure, its roll said beside it (2026-11-30)
                bad.append(f"P1 card {it['n']}: below-tier row drawn with the wanted figure '{r['text']}'")
                break
    for s in board["steps"]:
        for r in (s.get("folded") or {}).get("rows") or []:
            if ((r.get("then") or {}).get("game_name") or "") == "Crafting Bench":
                bad.append(f"P1 step {s['n']}: a folded row's next craft is 'Crafting Bench' with no craft named")
                break
    # Q (dispatcher 2026-11-25, replaces J): ↩ iff the step's card holds a wanted mod at tier and the outcome holds fewer (a folded row: the
    # card it comes back to); no row says "довести дороже" (that is the erasing step's window note, on every reroll step with a ↩)
    hq = lambda it: sum(1 for r in it["prefixes"] + it["suffixes"] if r.get("wanted") and not r["any"] and (r.get("tier") or {}).get("tag") != "below") if it else 0
    by_n0 = {it["n"]: it for it in board["items"]}
    # 2026-11-30: ... or the outcome holds fewer MADE wanted mods (not fractured, not the essence's own mod): an essence that wipes a made
    # Life and gives its Intelligence back went back, though the count of wanted mods stayed
    em = lambda it, fz=frozenset(): sum(1 for r in it["prefixes"] + it["suffixes"] if r.get("wanted") and not r["any"] and (r.get("tier") or {}).get("tag") not in ("below", "essence") and r.get("source") != "fractured" and r["text"] not in fz) if it else 0
    for s in board["steps"]:
        h0 = hq(items.get(s["on"]))
        fz = frozenset(r["text"] for r in s.get("always") or [])
        e0 = em(items.get(s["on"]), fz)
        for o in s["outcomes"]:
            if o["to"] in items and o["to"] != s["on"] and o["class"] in ("next", "back"):
                _gain = any(c.get("op") in ("add", "upgrade", "upgrade_roll", "fracture") and (c.get("row") or {}).get("wanted") for c in o.get("change") or []) \
                    and not any(c.get("op") in ("remove", "downgrade", "reroll", "rebuy") for c in o.get("change") or [])
                if (o["class"] == "back") != (((h0 > 0 and hq(items[o["to"]]) < h0) or em(items[o["to"]], fz) < e0) and not _gain) and not (items[o["to"]].get("loop_items") or 0) > 1:
                    bad.append(f"Q step {s['n']}: row to card {items[o['to']]['n']} is {o['class']}")
            if "довести дороже, чем начать заново" in (o.get("words") or ""):
                bad.append(f"Q step {s['n']}: a row says 'довести дороже'")
        for ln in (s.get("folded") or {}).get("lines") or []:
            for mk, n in _re.findall(r"(→|↩|↶) (\d+)", ln.get("words") or ""):
                if int(n) in by_n0 and (mk in ("↩", "↶")) != ((h0 > 0 and hq(by_n0[int(n)]) < h0) or em(by_n0[int(n)]) < e0):
                    bad.append(f"Q step {s['n']}: folded line mark {mk} {n}")
        if any(o["class"] == "back" for o in s["outcomes"]) and s["action"]["kind"] in ("essence", "chaos", "alchemy_reroll", "harvest_reforge", "fossil") \
                and not any(n.startswith("этот шаг стирает") for n in s.get("notes") or []):
            bad.append(f"Q step {s['n']}: a reroll step that loses wanted mods has no window note")
    by_n = {it["n"]: it for it in board["items"]}
    st_of = {items[s["on"]]["n"]: s for s in board["steps"] if s["on"] in items}
    for s in board["steps"]:
        ad = s["action"].get("adds")
        for note in s.get("notes") or []:
            mm = _re.match(r"крафт со станка снимается на шаге ([\d, или]+)", note)
            if not mm or not ad:
                continue
            named = [int(x) for x in _re.findall(r"\d+", mm.group(1))]
            has = lambda it: any(r.get("key") == ad.get("key") for r in it["prefixes"] + it["suffixes"])
            seen, todo = set(), [items[o["to"]]["n"] for o in s["outcomes"] if o["to"] in items and o["class"] != "again"]
            while todo:
                c = todo.pop()
                if c in seen or not has(by_n[c]):
                    continue
                seen.add(c)
                x = st_of.get(c)
                if x and x["action"]["kind"] != "remove_crafted":
                    todo += [items[o["to"]]["n"] for o in x["outcomes"] if o["to"] in items]
            for n in named:
                if n not in seen:
                    bad.append(f"F2 step {s['n']}: names removal at {n}, not reachable with the mod on the item")
    return bad


JUNK_TEXTS = ("any mod", "any mod or empty", "empty")


def _card_cats(it, side):
    """a card's rows of one side: named keys (a mod by its name, its tier, its mark), "рандомный" rows, "рандомный … или пусто" rows"""
    named, a, o = Counter(), 0, 0
    for r in it[side + "es"]:
        k = r["key"].split("|tag=")[0]
        if r["text"] == "any mod" and r.get("source") is None:
            a += 1
        elif r["text"] == "any mod or empty":
            o += 1
        elif r["text"] == "empty":
            pass
        else:
            named[k] += 1
    return named, a, o


def one_item_breaches(board: dict) -> list[str]:
    """Owner 2026-11-25 (memory board-card-is-one-item): a card is ONE item as the game shows it. I26 one rarity; I27 every row a named mod,
    "рандомный префикс/суффикс" (or "… или пусто"), or an empty slot, nothing else said about the item; I28 the items behind a card differ
    in nothing a player sees but the slots drawn "рандомный" / "или пусто"; I29 one craft per step; I30 "← N" names every card that leads
    in, and the first card after the buy is the item the buy and its opening orbs give; I31 the summary card adds up."""
    bad = []
    items = {it["id"]: it for it in board["items"]}
    for it in board["items"]:
        n = it["n"]
        views = it.get("views")
        # I26
        if it["rarity"] not in ("Normal", "Magic", "Rare"):
            bad.append(f"I26 card {n}: rarity {it['rarity']!r}")
        if views is not None and {v["rarity"] for v in views} != {it["rarity"]}:
            bad.append(f"I26 card {n}: drawn {it['rarity']}, stands for {sorted({v['rarity'] for v in views})}")
        if it.get("rarity_note") or it.get("note"):
            bad.append(f"I26 card {n}: a note beside the item {it.get('rarity_note') or it.get('note')!r}")
        # I27
        for r in it["prefixes"] + it["suffixes"]:
            if r.get("named") and not r.get("named_all"):
                bad.append(f"I27 card {n}: a row '{r['named']} or another mod'")
            if r.get("shown") and r.get("named_want") and r["shown"] != r["named_want"]["text"]:
                bad.append(f"I27 card {n}: a row {r['shown']!r}")
            if r["any"] and r["text"] not in JUNK_TEXTS:
                bad.append(f"I27 card {n}: an unnamed row {r['text']!r}")
        if it.get("properties") and not it.get("finish_card"):
            bad.append(f"I27 card {n}: free text on the item {it['properties']}")
        if it.get("unopened"):
            bad.append(f"I27/I30 card {n}: an item whose mods are not known (unopened)")
        # I28
        if views is None:
            continue
        for v in views:
            if v["offer"] != [r["key"] for r in it.get("offer") or []] or v["imprints"] != it.get("imprints", 0):
                bad.append(f"I28 card {n}: an item behind it holds another offer or imprint")
                break
            for side in ("prefix", "suffix"):
                named, a, o = _card_cats(it, side)
                anykey, orkey = f"{side}|any mod||", f"{side}|any mod or empty||"  # the plan's own "a mod or none" slot (a reroll's state)
                vn = Counter(k for k in v[side] if k.split("|tag=")[0] not in (anykey, orkey))  # a kept attack/caster tag is a random mod's
                if named - vn:
                    bad.append(f"I28 card {n}: draws {sorted((named - vn).elements())} that an item behind it lacks")
                    break
                extra = vn - named
                hard = list(extra.elements())  # A: a below-tier wanted mod is drawn as itself too
                if hard:
                    bad.append(f"I28 card {n}: an item behind it holds {hard} the card does not draw")
                    break
                rnd = sum(1 for k in v[side] if k.split("|tag=")[0] == anykey) + sum(extra.values())
                rmax = rnd + sum(1 for k in v[side] if k == orkey)
                if not (a <= rnd and rmax <= a + o):
                    bad.append(f"I28 card {n}: an item behind it has {rnd}-{rmax} random {side}es, the card draws {a} (+{o} 'или пусто')")
                    break
            else:
                continue
            break
    # I29 one craft per step: an open on a card is one orb (P: a free look or an orb chain is the buy's); the buy names at most one more
    for s in board["steps"]:
        gn = s["action"].get("game_name") or ""
        purchase = (items.get(s["on"]) or {}).get("purchase")  # the purchase card's step is the free look at the bought listing (2026-11-28)
        if s["on"] is not None and not purchase and ((s["action"]["kind"] == "open" and (not gn or ", " in gn)) or ", затем" in (s.get("title") or "")):
            bad.append(f"I29 step {s['n']}: more than one craft or an open on a card: {s.get('title')!r}")
    # P (dispatcher 2026-11-25): every currency use has the card of the item it is used on: the buy folds in only a free look or an orb chain
    buy_ = next((x for x in board["steps"] if x["on"] is None), {})
    gn_ = ((buy_.get("opens") or {}).get("game_name") or "")
    if gn_ and ", " not in gn_:
        bad.append(f"P the buy folds in the orb {gn_!r}: it needs the card of the bought item")
    # I30 "← N" names every other card with a row into the card; the buy's rows land on opened items
    into = {it["id"]: set() for it in board["items"]}
    for s in board["steps"]:
        if s["on"] is None:
            continue
        for o in s["outcomes"]:
            if o["to"] in items and o["to"] != s["on"] and o["class"] != "again":
                into[o["to"]].add(items[s["on"]]["n"])
        for r in (s.get("folded") or {}).get("rows") or []:  # L(2): a folded row that leads here counts too
            for k in [r.get("to")] + list((r.get("exits") or {}).keys()):
                if k in items and k != s["on"]:
                    into[k].add(items[s["on"]]["n"])
    # L(2): every drawn card but the first is reached by a drawn row, and the step sending it most arrivals does so by a drawn row; L(1):
    # no row onto a drawn card holding more wanted mods at tier than the step's card is folded
    held = lambda it: sum(1 for r in it["prefixes"] + it["suffixes"] if r.get("wanted") and not r["any"] and (r.get("tier") or {}).get("tag") != "below")
    drawn_in, all_in = {}, {}
    for s in board["steps"]:
        for o in s["outcomes"]:
            if o["to"] in items and o["to"] != s["on"]:
                drawn_in.setdefault(o["to"], {}).setdefault(s["id"], 0.0)
                drawn_in[o["to"]][s["id"]] += o["chance"] * s["uses_per_craft"]
                all_in.setdefault(o["to"], {}).setdefault(s["id"], 0.0)
                all_in[o["to"]][s["id"]] += o["chance"] * s["uses_per_craft"]
        for r in (s.get("folded") or {}).get("rows") or []:
            if r.get("to") in items and r["to"] != s["on"]:
                all_in.setdefault(r["to"], {}).setdefault(s["id"], 0.0)
                all_in[r["to"]][s["id"]] += r["chance"] * s["uses_per_craft"]
                if s["on"] in items and held(items[r["to"]]) > held(items[s["on"]]):
                    bad.append(f"L1 step {s['n']}: a row onto card {items[r['to']]['n']} (nearer the goal) is folded")
    first = next((it for it in board["items"] if it.get("kind") == "start"), None)
    for it in board["items"]:
        if it is first or it.get("finish_card"):
            continue
        if it["id"] not in drawn_in:
            bad.append(f"L2 card {it['n']}: no drawn row leads to it")
        elif all_in.get(it["id"]) and max(all_in[it["id"]].items(), key=lambda kv: kv[1])[0] not in drawn_in[it["id"]]:
            bad.append(f"L2 card {it['n']}: the step sending it most arrivals does so by a folded row")
    for it in board["items"]:
        ns = sorted(into[it["id"]])
        got = (it.get("returns_from") or {}).get("ns") or []
        if sorted(got) != ns:
            bad.append(f"I30 card {it['n']}: '← {got}' but rows come from {ns}")
    # I31 the summary card adds up to the board's mean and to the plan's mean number of actions
    S = board.get("summary")
    if not S:
        bad.append("I31 no summary card")
    else:
        if abs(S["mean"] - board["mean_chaos"]) > 0.005 * board["mean_chaos"]:
            bad.append(f"I31 summary {S['mean']:.2f} vs mean {board['mean_chaos']:.2f}")
        # C2: a summary row names the craft only, as the game names it: the step title's start, without what the step explains
        by_id = {x["id"]: x for x in board["steps"]}
        for r in S["rows"]:
            st = by_id.get(r.get("step"))
            if st is None or st.get("opens"):
                continue
            if not st["title"].startswith(r["title"]) or (st.get("always") and r["title"] != st["title"].split(": ")[0]) or (st["action"]["kind"] == "finish" and r["title"] != st["action"]["game_name"]):
                bad.append(f"I31 summary row '{r['title']}' is not the craft's name of step {st.get('n')} ('{st['title']}')")
                break
        ap = (board.get("stats") or {}).get("actions_plan")
        if ap and abs(S["actions"] - ap) > 0.01 * ap:
            bad.append(f"I31 summary actions {S['actions']:.2f} vs the plan's {ap:.2f}")
    return bad


def fits(v: dict, it: dict) -> bool:
    """does the concrete item `v` (a view) fit the drawing of card `it`: rarity, offer, imprint, every named row, the random counts"""
    if v["rarity"] != it["rarity"] or v["offer"] != [r["key"] for r in it.get("offer") or []] or v["imprints"] != it.get("imprints", 0):
        return False
    if sorted(v.get("imprint_of") or []) != sorted(it.get("imprint_of") or []):  # the imprint is drawn under the card ("отпечаток: …")
        return False
    for side in ("prefix", "suffix"):
        named, a, o = _card_cats(it, side)
        anykey, orkey = f"{side}|any mod||", f"{side}|any mod or empty||"
        vn = Counter(k for k in v[side] if k.split("|tag=")[0] not in (anykey, orkey))
        if vn != named:
            return False
        rnd = sum(1 for k in v[side] if k.split("|tag=")[0] == anykey)
        # an attack/caster tag the merge rule keeps (a lock follows) is seen on the item: the tags must agree
        vt = Counter(k.split("|tag=")[1] for k in v[side] if "|tag=" in k)
        # "(не атака)" (not_attack) on a card says the random mod holds no such tag: the view's tags must equal the card's positive ones
        ct = Counter(r["tag"] for r in it[side + "es"] if r["text"] == "any mod" and r.get("tag") and not r["tag"].startswith("not_"))
        if vt != ct:
            return False
        # a view with "or empty" slots (the bought item, B) stands for every count in its range: it fits when some count fits
        if max(a, rnd) > min(a + o, rnd + sum(1 for k in v[side] if k == orkey)):
            return False
    return True


def disjoint_breaches(board: dict) -> list[str]:
    """I32 (dispatcher 2026-11-25, A): no concrete item fits two cards' drawings (the player could not tell which card he holds)"""
    bad = []
    its = [it for it in board["items"] if it.get("views") is not None]
    act = {s["on"]: (s.get("action") or {}).get("label") for s in board["steps"]}
    looks = {x["id"]: {MR.view_look(v) for v in x.get("views") or []} for x in board["items"]}
    for it in its:
        if it.get("purchase"):
            continue  # the bought listing before a look: every item the look shows fits it (see below)
        for v in it["views"]:
            # the merge rule's one allowed overlap: the same look on cards of other actions (the plan decides by what no card shows;
            # bounded and reported by M3, stats.merge.same_look_cases; counted in report() as "same look, other action")
            # the purchase card is the bought listing before a look at it: every item the look shows fits it by design
            other = [x["n"] for x in board["items"] if x is not it and not x.get("finish_card") and not x.get("purchase") and fits(v, x)
                     and not (MR.view_look(v) in looks[x["id"]] and act.get(x["id"]) != act.get(it["id"]))]
            if other:
                bad.append(f"I32 card {it['n']}: an item behind it also fits card(s) {other}")
                break
    return bad


def lookalike_breaches(board: dict) -> list[str]:
    """S (dispatcher 2026-11-25): the look-alike mark is decided on items. S1: every row marked "на вид как …" / "такой же предмет …"
    holds an item that fits the drawing of a card another row of its step leads to (or another row's item fits its own card); S2: within
    one step no two rows that go to different places carry the same words unless they are such a pair and one of them is marked."""
    bad = []
    items = {it["id"]: it for it in board["items"]}
    marks = (W.V["op"]["hidden_alt_fold"], W.V["op"]["hidden_alt_row"], W.V["op"]["hidden_alt"])

    def fit(views, to):
        return to in items and not items[to].get("finish_card") and any(fits(v, items[to]) for v in views or [])

    for s in board["steps"]:
        rows = [{"w": o.get("words") or "", "views": o.get("views"), "to": o["to"], "id": f"row {o.get('label') or o['to']}", "fold": False}
                for o in s["outcomes"] if o["class"] != "again"]
        again = [o["to"] for o in s["outcomes"] if o["class"] == "again"]
        rows += [{"w": r.get("words") or "", "views": r.get("views"), "to": r.get("to") or f"folded{i}", "id": f"folded row {i}", "fold": True}
                 for i, r in enumerate((s.get("folded") or {}).get("rows") or [])]
        cards = [x["to"] for x in rows if not x["fold"]] + again
        for x in rows:
            # the row's words without a look-alike mark (a caption telling cards apart by their random counts is part of the words)
            b_ = x["w"].split(" — ")[0]
            for m_ in marks:
                b_ = b_.split(" · " + m_)[0].split(m_)[0]
            x["base"] = b_.rstrip(" ·")
            x["marked"] = any(m in x["w"] for m in marks)
        def pair(x, y):
            return fit(x["views"], y["to"]) or fit(y["views"], x["to"])
        for x in rows:
            if x["marked"] and not (any(pair(x, y) for y in rows if y is not x and y["to"] != x["to"])
                                    or any(c != x["to"] and fit(x["views"], c) for c in cards)):
                bad.append(f"S1 step {s['n']} {x['id']}: marked as a look-alike, but its item fits no card another row leads to: {x['w'][:90]!r}")
        for i, x in enumerate(rows):
            for y in rows[i + 1:]:
                if x["base"] and x["base"] == y["base"] and x["to"] != y["to"] and not ((x["marked"] or y["marked"]) and pair(x, y)):
                    bad.append(f"S2 step {s['n']}: two rows read {x['base'][:70]!r} but are not one item to the player ({x['id']}, {y['id']})")
    return bad


def start_breaches(board: dict) -> list[str]:
    """I33 (B, dispatcher 2026-11-25): the card the purchase is drawn on shows what the player really holds. A bought Magic or Rare item
    is searched by the mods the target names only (stats.start.named), so every other slot of it is "рандомный … или пусто" (never
    drawn empty, never a bare "рандомный"); a Normal one has no mod; an unopened listing has no named row."""
    st = (board.get("stats") or {}).get("start")
    if st is None:
        return ["I33 board.json carries no stats.start (rebuild with build.py)"]
    bad = []
    # the purchase's card: the one drawn as the start, else the card the buy most often leads to (ids are renumbered by finish.py)
    card = next((it for it in board["items"] if it.get("kind") == "start"), None)
    if card is None:
        buy = next((x for x in board["steps"] if x["on"] is None), None)
        tos = sorted((o for o in (buy or {}).get("outcomes", []) if o["to"] in {i["id"] for i in board["items"]}), key=lambda o: -o["chance"])
        card = next((it for it in board["items"] if tos and it["id"] == tos[0]["to"]), None)
    if card is None:
        return bad if st.get("unopened") else ["I33 the purchase's card is not drawn"]
    if card["rarity"] != st["rarity"] and not st.get("unopened"):
        bad.append(f"I33 card {card['n']}: drawn {card['rarity']} but the purchase is {st['rarity']}")
    if st.get("bought_free"):
        named = Counter(st["named"])
        for side, key in (("prefix", "prefixes"), ("suffix", "suffixes")):
            for r in card[key]:
                if named[r["key"]] > 0:
                    named[r["key"]] -= 1
                elif r["text"] in ("empty", "any mod"):
                    bad.append(f"I33 card {card['n']}: a free {side} slot of the bought item drawn '{r['text']}' (the search does not name it)")
                    break
        if +named:
            bad.append(f"I33 card {card['n']}: the bought item's named mods {sorted(+named)} are not on its card")
    elif st["rarity"] == "Normal" and any(r["text"] not in ("empty",) for r in card["prefixes"] + card["suffixes"]) and card.get("kind") == "start" and not card.get("purchase"):
        bad.append(f"I33 card {card['n']}: a bought Normal item drawn with a mod")
    return bad


def one_item_report(board: dict) -> dict:
    """for the report: cards drawn, cards using "рандомный … или пусто", cards no item check covers (finish cards)"""
    return {"cards": len(board["items"]),
            "or_empty_cards": [it["n"] for it in board["items"] if any(r["text"] == "any mod or empty" for r in it["prefixes"] + it["suffixes"])],
            "no_views": [it["n"] for it in board["items"] if it.get("views") is None]}


def text_breaches(dump: str, board: dict | None = None) -> list[str]:
    """G1 (agent 9): no English frame words of a requirement left in the Russian text; X2: no list line with a stray ')'."""
    bad = [f"G1 dump line {i + 1}: {ln.strip()[:90]!r}" for i, ln in enumerate(dump.splitlines()) if " or more" in ln or " or less" in ln]
    if board is not None:
        t = board["target"]
        tgt_all = {r["text"] for r in t["prefixes"] + t["suffixes"] + [x for g in t.get("groups") or [] for x in g["rows"]] if not r.get("any")}
        import re
        for i, ln in enumerate(dump.splitlines()):
            # I24 in the text: every "(не нужен)" names a mod no target requirement holds
            m = re.match(r"\s*[PS] (.+?) \(не нужен\)", ln)
            if m and m.group(1) in tgt_all:
                bad.append(f"I24 dump line {i + 1}: target mod drawn as not needed: {ln.strip()[:90]!r}")
            # I25 in the text: a mark ↩ only beside "заново", and a row line that says "заново" (not "купить заново") has ↩ or ✗
            body = ln.replace("купить заново", "").replace("перековывает предмет заново", "")
            if re.match(r"\s*(… )?[<\d]", ln) and "заново" in body and "↩" not in ln and "✗" not in ln:
                bad.append(f"I25 dump line {i + 1}: says 'заново' without ↩: {ln.strip()[:90]!r}")
    return bad


def report(board: dict) -> list[str]:
    out = []
    for s in board["steps"]:
        f = s.get("folded")
        if f and f["chance"] * s["uses_per_craft"] > 0.05 * max(s["uses_per_craft"], 1e-9) and f["chance"] > 0.05:
            out.append(f"I8 step {s['n']}: folded {f['chance']:.1%} of its uses")
    act = {s["on"]: (s.get("action") or {}).get("label") for s in board["steps"]}
    seen = {}
    for x in board["items"]:
        if x.get("finish_card") or x.get("kind") in ("buy", "goal"):
            continue
        for lk in {MR.view_look(v) for v in x.get("views") or []}:
            seen.setdefault(lk, set()).add((x["n"], act.get(x["id"])))
    pairs = [sorted(n for n, _ in v) for v in seen.values() if len({a for _, a in v}) > 1]
    if pairs:
        out.append(f"M3 same look, other action on the board: cards {pairs}")
    if (board.get("stats") or {}).get("big_row_needs"):
        out.insert(0, f"I18 waived: the 20% rows alone need {board['stats']['big_row_needs']} cards (> 45): plan-side, H61")
    return out
