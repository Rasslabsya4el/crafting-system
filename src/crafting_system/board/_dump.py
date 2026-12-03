"""The board read back as plain text, exactly as a reader sees it (every card with its rows, every step with its outcome rows: chance · what
happened · → where), then a lint (`dump(board)`, `lint(board, text)`)."""

import math
import re

from ._words import V


def hu(x: float, d: int) -> float:
    """one rounding rule for every figure (board.js hu): half up on the decimal value (1.65 -> 1.7 on every step)"""
    return math.floor(x * 10 ** d + 0.5 + 1e-9) / 10 ** d


def pct(p: float) -> str:
    """One rule for every percent (the renderer's `pc` is the same): 100% only for a certain outcome; a chance below 1 never prints 100%."""
    if p >= 1 - 1e-9:
        return "100%"
    if p < 0.0001:
        return "<0,01%"
    x = p * 100
    s = f"{hu(x, 1):.1f}" if x >= 1 else f"{hu(x, 2):.2f}"  # one decimal from 1%: rows of a step add up to 100% within 0.1 per row
    # never strip ".0": one row says 1,0% when its neighbours say 1,5% (readers: "1%" beside "1,0%" reads as two rules)
    if s == "100" or s == "100.0":
        s = "99.9"
    return s.replace(".", ",") + "%"


def cents(c: float) -> str:
    """the craft's whole cost, to the cent (the figure of the launch table and the route page), 2026-11-30"""
    return f"{c:,.2f}".replace(",", " ").replace(".", ",") + " c"


def money(c: float) -> str:
    c = hu(c, 2) if c < 10 else hu(c, 0)  # the band by the printed value: never "10,00 c" beside "10 c"; 2026-11-30: two decimals below 10 c (R12 reader: 1,3 c x 31,5 did not give the step's 40 c)
    if c >= 100:
        s = f"{c:,.0f}".replace(",", " ")
    elif c >= 10:
        s = f"{c:.0f}"
    else:
        s = f"{c:.2f}".replace(".", ",")
    return s + " c"


def times(x: float) -> str:
    if x < 1:  # two significant digits, never "0,0" (C, dispatcher 2026-11-25)
        return "<0,01" if x < 0.01 else f"{x:.2g}".replace(".", ",")
    x = hu(x, 1)
    return (f"{x:.1f}" if x < 100 else f"{x:,.0f}".replace(",", " ")).replace(".", ",")


def page_tag(letter: str, r: dict) -> str:
    """the chip the page draws before a row (board.js tagOf + item.js tagText): P1, S3+, S↓, S0; the bare letter where no tier is asked"""
    t = (r.get("tier") or {}).get("tag") or ""
    if t == "below":
        return letter + "↓"
    if t == "essence" or (not t and (r.get("tier") or {}).get("essence")):
        return letter + "0"
    if not t or t == "any":
        return letter
    return letter + re.sub(r"-T", "-", re.sub(r"^T", "", t))


def tier_text(t: dict) -> str:
    tag = t.get("tag") or ""
    out = ""
    if tag == "any":
        out = V["tier"]["any"]
    elif tag == "below":  # the asked tier with a low roll is said by its value (a Divine Orb lifts it), a lower tier blocks the asked one
        out = (V["tier"]["below_roll"] + (f" ({V['tier']['rolled']} {t['rolled_words'].replace(' or ', ' или ').replace(' to ', '–')})" if t.get("rolled_words") else "")) if t.get("roll_min") else V["tier"]["below"]
    elif tag.endswith("+"):
        out = f"{tag[:-1]} {V['tier']['plus']}"
    elif tag and tag != "essence":
        out = tag
    if t.get("essence"):
        out = (out + " · " if out and tag != "essence" else "") + V["source"]["essence"]
    if t.get("roll_min") and tag != "below":
        out += f" · {V['tier']['roll_min']} {'/'.join(map(str, t['roll_min']))}"
    return out


def mod_name(r: dict) -> str:
    """A row named in an outcome: its text and tier (the game's words), its source mark."""
    if r["any"]:
        return V["any_row"]["one"] + " (" + V["any_row"][r["side"]] + ")" if r["side"] in ("prefix", "suffix") else V["any_row"]["one"]
    t = tier_text(r["tier"])
    src = V["source"].get(r["source"] or "", "")
    return r["text"] + (f" [{t}]" if t else "") + (f" ({src})" if src else "")


def named(r: dict, junk: str) -> str:
    """An unwanted row a step's title names (build.name_forced): by its name, "or" the plain words when not every item holds it."""
    if r.get("tell"):  # same look, other action: the random mod's family that tells this card from its look-alike
        return V["any_row"]["tell"].replace("{junk}", junk).replace("{t}", r["tell"])
    if not r.get("named"):
        return junk
    if r.get("named_want"):  # B1: a target mod is drawn as the wanted row (its tier), "или ..." where the card's items may lack it
        t = tier_text(r["named_want"]["tier"])
        return r["named_want"]["text"] + (f"  [{t}]" if t else "") + (r["shown"][len(r["named_want"]["text"]):] if r.get("shown") else "")
    return V["any_row"]["named" if r.get("named_all") else "named_or"].replace("{t}", r["named"]).replace("{junk}", junk)


def card_lines(it: dict, indent: str = "  ", goal: bool = False) -> list[str]:
    goal = goal and not it.get("finished_rows")  # a finished item drawn from the plan's end states shows its random and open slots too
    head = f"{it['base']} · {it['rarity']}" + (f" · {V['card']['ilvl']} {it['item_level']}" if it.get("item_level") else "") + (" · " + ", ".join(it["influences"]) if it.get("influences") else "")
    out = [indent + head]
    for r in it.get("implicits") or []:
        out.append(indent + f"  I {r['text']}")
    for side, tag in (("prefixes", "P"), ("suffixes", "S")):
        for r in it[side]:
            # as the card draws it: an unwanted mod is "рандомный префикс/суффикс"; an open slot is its own row "пусто" (owner, 2026-11-25:
            # every slot of the item is a row: the named mod, a random one, or empty; drawn since 2026-11-30, readers missed a free slot)
            if r["text"] == "empty":
                if not goal:
                    out.append(indent + f"  {tag} {V['any_row']['empty_slot']}")
                continue
            if r["text"] == "any mod or empty":  # a slot a reroll card leaves open: an unwanted mod on some of its items, empty on others
                if goal:  # the target: what else it holds does not matter
                    continue
                out.append(indent + f"  {tag} {named(r, V['any_row'][r['side']] + ' ' + V['any_row']['or_empty'])}")
                continue
            if r["text"] == "any mod":
                src = V["source"]["fractured"] if r.get("source") == "fractured" else ""
                junk = V["any_row"][r["side"]] + (" (" + V["junk_tag"][r["tag"]] + ")" if r.get("tag") else "")
                out.append(indent + f"  {tag} {named(r, junk)}" + (f"  ({src})" if src else ""))
                continue
            t = tier_text(r["tier"])
            src = V["source"].get(r["source"] or "", "")
            out.append(indent + f"  {page_tag(tag, r)} {r.get('label_text') or r['text']}" + (f"  [{t}]" if t else "") + (f"  ({src})" if src else ""))
    for pr in it.get("properties") or []:  # what a finish gives (quality, catalyst)
        out.append(indent + f"  {pr}")
    if it.get("groups_window"):
        out.append(indent + "  окно цели (по клику, не на доске):")
    for g in it.get("groups") or []:
        out.append(indent + f"  {g['heading']}")
        for r in g["rows"]:
            t = tier_text(r["tier"])
            out.append(indent + f"    {page_tag('P' if r['side'] == 'prefix' else 'S', r)} {r['text']}" + (f"  [{t}]" if t else ""))
    for r in it.get("offer", []):
        out.append(indent + f"  ? {r['text']}" + (f"  [{tier_text(r['tier'])}]" if tier_text(r["tier"]) else ""))
    for nm in it.get("imprint_names") or ([str(it["imprints"])] if it.get("imprints") else []):
        out.append(indent + f"  {V['card']['imprint']}: {nm}")
    return out


def change_text(o: dict, items: dict) -> str:
    parts = []
    for c in o["change"]:
        op = c["op"]
        if op == "reroll":
            keeps = ", ".join(mod_name(r) for r in c["keeps"])
            got = ", ".join(mod_name(r) for r in c["got"])
            head = f"{V['op']['reroll']} {keeps}" if keeps else V["op"]["reroll_all"]
            if c.get("always"):
                head += f"; {V['op']['always']} " + ", ".join(mod_name(r) for r in c["always"])
            parts.append(head + "; " + (f"{V['op']['reroll_got']} {got}" if got else V["op"]["reroll_none"]))
        elif op in ("add", "remove", "upgrade", "upgrade_roll", "downgrade", "fracture", "pick"):
            n = c.get("count", 1)
            parts.append(f"{V['op'][op]} {mod_name(c['row'])}" + (f" ×{n}" if n > 1 else ""))
        elif op == "rarity":
            parts.append(f"{V['op']['rarity']} {V['rarity'].get(c['value'], c['value'])}")
        elif op == "unveil":
            parts.append(V["op"]["unveil"] + " " + " / ".join(mod_name(r) for r in c["got"]))
        elif op in ("rebuy", "imprint", "restore"):
            parts.append(V["op"][op])
        elif op == "buy":
            got = ", ".join(mod_name(r) for r in c["got"])
            parts.append(V["op"]["buy"] + (f": {got}" if got else ""))
        else:
            parts.append("?" + op)
    return ", ".join(parts) if parts else ""


def dest(o: dict, items: dict) -> str:
    g = V["class"][o.get("glyph") or o["class"]]
    if o["class"] == "goal":
        return f"{g} {V['dest']['goal']}"
    if o["class"] == "again":
        return f"{g} {V['dest']['again']}"
    n = items[o["to"]]["n"] if o["to"] in items else ""
    if o["class"] == "rebuy":
        return f"{g} {V['dest']['rebuy']}"
    return f"{g} {n}" + (f" {o['label']}" if o.get("label") else "")


def action_text(s: dict) -> str:
    a = s["action"]
    if a["kind"] in V["action"]:
        name = V["action"][a["kind"]] + (f" ({a['game_name']})" if a["game_name"] else "")
    else:
        name = a["game_name"]
    if a.get("adds"):
        name += ": " + mod_name(a["adds"])
    return name


def dump(board: dict) -> str:
    items = {it["id"]: it for it in board["items"]}
    steps = {s["on"]: s for s in board["steps"]}
    L = []
    L.append(f"{board['craft']} · {V['proof'][board['proof']['status']]} · {cents(board['mean_chaos'])}")
    L.append("  ".join(f"{V['class'][k]} {V['legend'][k]}" for k in ("goal", "next", "back", "back_part", "rebuy", "again")))
    if board.get("legend_text"):
        L.append(board["legend_text"])
    L.append(V["legend_marks"])
    L.append("ЦЕЛЬ:")
    L += card_lines(board["target"], goal=True)
    S = board.get("summary")
    if S:  # rule 3: the summary card beside the goal (its window lists every row)
        dv = f" (≈ {S['mean'] / S['divine_rate']:,.0f} Divine по {S['divine_rate']:.1f} c)".replace(",", " ").replace(".", ",") if S.get("divine_rate") else ""
        L.append(f"СВОДКА (карточка рядом с целью): {V['summary']['title']}: {cents(S['mean'])}{dv} · {times(S['actions'])} {V['summary']['actions']}")
        for h_ in S.get("head") or []:
            L.append("  " + h_)
        L.append("  " + " · ".join(V["summary"]["cols"]))
        nm = lambda r: str(r["n"]) if r["n"] is not None else ("…" if r.get("folded") else V["summary"]["buy"])
        for r in S["rows"][:S["shown"]]:
            L.append(f"  {nm(r)} · {r['title']} · ×{times(r['uses'])} · {money(r['cost'])}")
        if S.get("rest"):
            L.append(f"  {S['rest']['words']} · ×{times(S['rest']['uses'])} · {money(S['rest']['cost'])}")
            L.append(f"  окно сводки: {V['summary']['window']}:")
            for r in S["rows"]:
                L.append(f"    {nm(r)} · {r['title']} · ×{times(r['uses'])} · {money(r['cost'])}")
    L.append("")
    order = [None] + [it["id"] for it in board["items"]]
    for iid in order:
        s = steps.get(iid)
        if iid is not None:
            it = items[iid]
            back = (it.get("returns_from") or {}).get("words", "")
            L.append(f"[{it['n']}]" + (f"  {back}" if back else ""))
            L += card_lines(it)
        if s is None:
            L.append("")
            continue
        head = f"  ШАГ {s['n']}: " if iid is not None else "  "
        L.append(f"{head}{s['title']} · {(cents if iid is None and s['action']['price_each_chaos'] >= 10 else money)(s['action']['price_each_chaos'])}")  # the buy to the cent, as the summary (R20 reader 7)
        for o in s["outcomes"]:
            L.append(f"    {pct(o['chance'])} · {o['words'] + ' · ' if o['words'] else ''}{dest(o, items)}")
        if s.get("folded"):
            f = s["folded"]
            fl = f["lines"] if "lines" in f else [{"chance": f["chance"], "words": V["folded"]}]
            for j, ln in enumerate(fl):
                last = j == len(fl) - 1
                L.append(f"    … {pct(ln['chance'])} · {ln['words']}" + (f" · ≈ {money(f['cost_per_craft'])} {V['fold']['cost']}" if last and f["cost_per_craft"] >= 0.005 else ""))
        # the step's window (by a click on the step; never on the board): its numbers per craft, its notes, every row's whole list
        L.append(f"  окно шага (по клику, не на доске): {V['window']['uses']}: {times(s['uses_per_craft'])} · {V['window']['cost']}: {money(s['cost_per_craft'])}")
        for nt in s.get("notes") or []:
            L.append(f"    {nt}")
        for o in s["outcomes"]:  # a row cut to "или ещё N": its whole list
            if o.get("alt_list"):
                L.append(f"    {V['fold']['alt_head'].replace('{p}', pct(o['chance']))}:")
                for a in o["alt_list"]:
                    L.append(f"      {pct(a['chance'])} · {a['words']}")
        if s.get("folded") and s["folded"].get("rows"):
            L.append(f"    {V['fold']['window_head']}:")
            for r in s["folded"]["rows"]:
                L.append(f"      {pct(r['chance'])} · {r.get('words', '')}" + (f" · {V['fold']['then']} {r['then_words']}" if r.get("then_words") else "") + f" · {r.get('exit_words', '')}")
        L.append("")
    # the page draws the target card as the finished item: every "✓ готово" row lands on it (its card is drawn here again, at the end)
    if not any(it.get("finish_card") for it in board["items"]):
        L.append("[✓]  " + V["card"]["finished"])
        infl = next((it.get("influences") for it in board["items"] if it.get("influences")), [])
        L += card_lines(dict(board["target"], influences=board["target"].get("influences") or infl), goal=True)
        L.append("")
    return "\n".join(L)


ENGLISH = re.compile(r"\b(on the bought|add a|Pick \d|replacing|Beastcraft|Bench craft|restart|the bought|tier too low|any tier|or better|essence only)\b")


def lint(board: dict, text: str) -> list[str]:
    bad = []
    rows_text = set()
    for it in board["items"] + [board["target"]]:
        for r in it["prefixes"] + it["suffixes"] + it.get("offer", []) + it.get("implicits", []) + [x for g in it.get("groups") or [] for x in g["rows"]]:
            rows_text.add(r["text"])
    for n, line in enumerate(text.splitlines(), 1):
        scrub = line
        for t in sorted(rows_text, key=len, reverse=True):
            scrub = scrub.replace(t, "")
        if ENGLISH.search(scrub):
            bad.append(f"line {n}: planner English: {line.strip()}")
        if "?" in scrub.replace("  ? ", ""):
            bad.append(f"line {n}: '?' : {line.strip()}")
        if "без изменений" in line:
            bad.append(f"line {n}: 'без изменений': {line.strip()}")
        if "%" in scrub and not re.match(r"^\s+(<?[\d,]+%|100%) · ", line):
            bad.append(f"line {n}: percent outside an outcome row: {line.strip()}")
    for s in board["steps"]:
        for o in s["outcomes"]:
            if o["class"] not in ("again",) and not o["change"] and not o.get("merged"):
                bad.append(f"step {s['n']}: an outcome that is not 'again' says nothing ({o['class']} → {o['to']})")
    return bad
