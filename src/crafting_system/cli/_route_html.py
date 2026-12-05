"""The route view as one HTML page: `render_page(page) -> str`.

Self-contained HTML5: the style is inline and follows the accepted prototype (light and dark by
`prefers-color-scheme`), there is no script, no external file and no font or CDN, so the page opens offline.
Every text goes through `html.escape`. The only address in the page is the trade search link of a buy
step, opened by the owner (`rel="noopener noreferrer" target="_blank"`); the program never requests it.
Rows are `.rw` grids: the step card (`id` = the row's anchor) on the left, the item card of the state after
it on the right, `↓` between rows. The goal card and the target item card are the top row, a `.tg` border
marks the target and the final state. Deterministic: the same page model gives the same bytes.
"""

import re
from dataclasses import replace
from html import escape

from crafting_system.planner import HEADING
from ._route_card import ItemCard, Slot

CSS = """\
:root{--text-primary:#1f1e1d;--text-secondary:#5f5e5a;--text-muted:#6b6a64;--text-warning:#854f0b;--text-success:#27500a;--text-accent:#3c3489;--text-link:#1a5fb4;
--bg-success:#eaf3de;--bg-accent:#eeedfe;--border:#d3d1c7;--border-success:#97c459;--border-accent:#afa9ec;--border-warning:#ef9f27;--surface-0:#ffffff;--surface-1:#f8f7f3}
@media (prefers-color-scheme: dark){:root{--text-primary:#f1efe8;--text-secondary:#b4b2a9;--text-muted:#9c9a92;--text-warning:#fac775;--text-success:#c0dd97;--text-accent:#cecbf6;--text-link:#8ab4f8;
--bg-success:#173404;--bg-accent:#26215c;--border:#444441;--border-success:#3b6d11;--border-accent:#534ab7;--border-warning:#854f0b;--surface-0:#1f1e1d;--surface-1:#2c2c2a}}
body{margin:0;padding:16px;background:var(--surface-0);color:var(--text-primary);font-family:system-ui,sans-serif}
main{max-width:980px;margin:0 auto}
h1{font-size:18px;font-weight:500;margin:0 0 8px}
h2{font-size:16px;font-weight:500;margin:22px 0 10px}
nav{font-size:12px;margin:0 0 6px;display:flex;gap:12px}
a{color:var(--text-link)}
.rw{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:10px;align-items:start}
@media (max-width:640px){.rw{grid-template-columns:1fr}}
.cd{border:0.5px solid var(--border);border-radius:12px;padding:10px 12px;background:var(--surface-1);font-size:12px;line-height:1.45}
.cd h3{font-size:14px;font-weight:500;margin:0 0 6px}
.f{display:grid;grid-template-columns:104px minmax(0,1fr);gap:4px 8px}
.k{color:var(--text-muted)}.v{color:var(--text-primary)}.vl{color:var(--text-warning)}
.nm{font-size:13px;font-weight:500;margin-bottom:3px}
.pr{display:flex;flex-wrap:wrap;gap:3px;margin-bottom:4px}
.pl{font-size:11px;border:0.5px solid var(--border);border-radius:4px;padding:0 5px;color:var(--text-secondary)}
.sd{font-size:11px;color:var(--text-muted);margin:5px 0 2px}
.gh{font-size:11px;color:var(--text-primary);border-left:2px solid var(--border-success);padding-left:6px;margin:8px 0 2px}
.s{font-size:12px;padding:2px 7px;border-radius:6px;margin:2px 0;border:0.5px solid var(--border)}
.w{background:var(--bg-success);color:var(--text-success);border-color:var(--border-success)}
.c{background:var(--bg-accent);color:var(--text-accent);border-color:var(--border-accent)}
.m{color:var(--text-primary)}
.a{color:var(--text-secondary)}.e{border-style:dashed;color:var(--text-muted);background:transparent}.i{color:var(--text-secondary);background:transparent}
.n{opacity:.85}
.b{font-size:11px;border:0.5px solid var(--border-warning);color:var(--text-warning);border-radius:4px;padding:0 4px;margin-left:4px}
.ar{text-align:center;color:var(--text-muted);font-size:14px;margin:2px 0}
.tg{border:1px solid var(--border-success)}.ml div{margin:1px 0}
.cap{font-size:12px;font-weight:500;color:var(--text-primary);margin:0 0 4px}
.go{font-size:13px;border:1px solid var(--border-accent);border-radius:12px;padding:10px 14px;background:var(--surface-1);line-height:1.5}
.go ol{margin:4px 0 4px 18px;padding:0}.go li{margin:3px 0}
details{margin:6px 0}summary{cursor:pointer;color:var(--text-link)}
.cards{display:flex;flex-direction:column;gap:8px}
"""
RECIPE_CSS = ".rc h2{margin:0 0 8px}.rc h3{font-size:14px;font-weight:500;margin:10px 0 4px}.rp{margin:0 0 10px}.ri{padding-left:12px;text-indent:-12px}\n"  # only on a page with a recipe (#2094)

_TONES = {"wanted": "w", "mod": "m", "crafted": "c", "any": "a", "empty": "e", "implicit": "i"}


def _link(href: str, text: str, external: bool = False) -> str:
    rel = ' rel="noopener noreferrer" target="_blank"' if external else ""
    return f'<a href="{escape(href, quote=True)}"{rel}>{escape(text)}</a>'


def _more(line) -> str:
    """The entries a line does not name, in a "details" element that is closed by default; every one is in the page."""
    if not line.more:
        return ""
    title = line.more_title or f"the other {len(line.more):,}"
    if getattr(line, "more_apart", False):  # entries that are sentences of their own (the batches of the search, #1161): one to a line
        return f"<details><summary>{escape(title)}</summary>{''.join(f'<div>{escape(entry)}</div>' for entry in line.more)}</details>"
    return f"<details><summary>{escape(title)}</summary>{escape(', '.join(line.more))}</details>"


_ARROW = re.compile(r"^→ (step \d+)$")


def _line(line) -> str:
    if line.href is None:
        return escape(line.text) + _more(line)
    external = not line.href.startswith("#")
    if line.anchor:
        arrow = _ARROW.match(line.anchor)
        at = line.text.rfind(arrow.group(1)) if arrow else -1
        if at >= 0 and not line.text[at + len(arrow.group(1)) : at + len(arrow.group(1)) + 1].isdigit():
            # the row already says "go to step 4": the link is on those words, not a second "→ step 4" after them (readers of unseen pages)
            end = at + len(arrow.group(1))
            return escape(line.text[:at]) + _link(line.href, line.text[at:end], external) + escape(line.text[end:])
        return f"{escape(line.text)} {_link(line.href, line.anchor, external)}"
    return _link(line.href, line.text, external)


def _field(field) -> tuple[str, str]:
    lines = "".join(f"<div>{_line(line)}</div>" for line in field.lines)
    cls = "vl" if field.tone == "warn" else "v"
    return f'<div class="k">{escape(field.label)}</div>', f'<div class="{cls} ml">{lines}</div>'


def _fields(fields) -> str:
    cells = "".join("".join(_field(field)) for field in fields)
    return f'<div class="f">{cells}</div>'


def _leaves_out(fields) -> str:
    """The section "What this answer leaves out" of the goal card: a heading and one field to a group of limits; nothing when there are none."""
    if not fields:
        return ""
    groups = "".join(
        f'<div class="k">{escape(field.label)}</div><div class="v ml">' + "".join(f"<div>{_line(line)}</div>" for line in field.lines) + "</div>"
        for field in fields
    )
    return f'<div><div class="sd">{escape(HEADING)}</div>{groups}</div>'


def _slot(slot: Slot) -> str:
    note = f'<span class="n"> · {escape(slot.note)}</span>' if slot.note else ""
    marks = "".join(f'<span class="b">{escape(mark)}</span>' for mark in slot.marks)
    return f'<div class="s {_TONES[slot.tone]}">{escape(slot.text)}{note}{marks}</div>'


def _item(card: ItemCard, target: bool = False, caption: str = "") -> str:
    parts = [
        f'<div class="cd{" tg" if target else ""}">',
        *([f'<div class="cap">{escape(caption)}</div>'] if caption else []),
        f'<div class="nm">{escape(card.name)}</div>',
        '<div class="pr">' + "".join(f'<span class="pl">{escape(p)}</span>' for p in card.properties) + "</div>",
    ]
    if card.implicits:
        parts.append('<div class="sd">Implicit</div>')
        parts += [_slot(slot) for slot in card.implicits]
    if card.enchantments:
        parts.append('<div class="sd">Enchantment</div>')
        parts += [f'<div class="s i">{escape(text)}</div>' for text in card.enchantments]
    parts.append('<div class="sd">Prefixes</div>')
    parts += [_slot(slot) for slot in card.prefixes]
    parts.append('<div class="sd">Suffixes</div>')
    parts += [_slot(slot) for slot in card.suffixes]
    for group in card.groups:  # a group once: its heading, its members under it; one said in its side's slots is drawn there only (#1787)
        if group.slot is not None:
            continue
        parts.append(f'<div class="gh">{escape(group.heading)}</div>')  # its own style: not a third list of the item beside Prefixes and Suffixes
        parts += [_slot(slot) for slot in group.members]
    if card.offer:
        parts.append('<div class="sd">Unveil offer</div>')
        parts += [_slot(slot) for slot in card.offer]
    parts.append("</div>")
    return "".join(parts)


def _others(n: int, what: str) -> str:
    """The caption of a closed element of cards: "the card of the other result", "the cards of the other 3 results" (#2115: "the other 1 results")."""
    return f"the card of the other {what}" if n == 1 else f"the cards of the other {n} {what}s"


def _branches(branches) -> str:
    """The branch cards, each under its caption; the cards of the rows a step's list folds sit in one closed element, where those rows are."""
    out, folded = [], []

    def close() -> None:
        if folded:
            out.append(f"<details><summary>{escape(_others(len(folded), 'row'))}</summary>{''.join(folded)}</details>")
            folded.clear()

    for branch in branches:
        drawn = f'<div class="sd">{escape(branch.caption)}</div>{_item(branch.card, target=branch.final)}'
        if getattr(branch, "folded", False):
            folded.append(drawn)
        else:
            close()
            out.append(drawn)
    close()
    return "".join(out)


def _section(section, heading: bool) -> str:
    out = [f'<section id="{escape(section.anchor, quote=True)}">']
    if heading:
        out.append(f"<h2>{escape(section.title)}</h2>")
    out.append(
        '<div class="rw"><div class="cd tg"><h3>Route goal</h3>'
        + _fields(section.goal.fields)
        + _leaves_out(section.goal.leaves_out)
        + "</div>"
        + _item(section.goal.target, target=True)
        + "</div>"
    )
    for row in section.rows:
        out.append('<div class="ar">↓</div>')
        # the card after the step is drawn as the target only when no branch card is: a joined card of the target and other items is no target (#1675)
        items = _item(row.after, target=row.final and not any(branch.final for branch in row.branches))
        if row.branches:  # the card of each branch under its own caption, and no uncaptioned card above them (#1683)
            items = "<div>" + (items if getattr(row, "after_drawn", True) else "") + _branches(row.branches) + "</div>"
        out.append(
            f'<div class="rw"><div class="cd" id="{escape(row.anchor, quote=True)}">'
            f"<h3>{row.number}. {escape(row.title)}</h3>" + _fields(row.fields) + "</div>"
            + items
            + "</div>"
        )
    out.append("</section>")
    return "".join(out)


_TOP_LABELS = ("Route", "Proof", "Mean", "9 runs in 10", "Implicit", "Approximate inputs", "Prices")
PROOF_LABELS = ("Proof",)  # the goal card's field of the planner's proof sentence (`_route_proof.PROOF`)
SOURCES_TITLE = "Where each price and estimate comes from, in full"
SEARCH_TITLE = "The search in full: the planner's proof and every limit, as the text report says them"
SHOWN_CARDS = 8  # the most result cards a step shows open; the rest sit in one closed element, as its list folds its rows


def _place_short(outcome) -> str:
    if outcome.to is not None:
        return f"step {outcome.to}"
    return "again" if outcome.place == "use it again" else outcome.place


def _look_cards(at: int, caption: str, looks, chance_text) -> str:
    """The cards of one result whose items are of several kinds (`_route_view.Look`): its caption once, then a card per kind under its own
    caption ("Result of row 24, kind 1 of 4 (≈4.7% of uses)"), the kinds under 5% of the result in one closed element."""
    n = len(looks)
    cards = []
    for k, look in enumerate(looks, 1):
        where = f" → step {look.to}" if look.to is not None else f" → {look.place}" if look.place else ""
        cards.append((look.folded, _item(look.card, caption=f"Result of row {at}, kind {k} of {n} ({chance_text(look.chance)}){where}")))
    head = f'<div class="cd"><div class="cap">{escape(caption)}: {n} kinds of item, each its card below</div></div>'
    shown = "".join(card for folded, card in cards if not folded)
    rest = [card for folded, card in cards if folded]
    told = "the rarer kind" if len(rest) == 1 else f"the {len(rest)} rarer kinds"
    more = f"<details><summary>{escape(f'{told} of the result of row {at}')}</summary>{''.join(rest)}</details>" if rest else ""
    return head + shown + more


def _outcome_cards(row) -> str:
    """Each result of a step as its own card, its caption inside it ("Result of row 2 (≈66%): ... → step 3"); a result with no card is a one-line
    box (#1709 rule 7). The rarer middle results sit in one closed element, as the step's list folds them."""
    from ._route_view import chance_text  # the page's one chance format

    drawn = []
    for at, outcome in enumerate(row.outcomes, 1):
        caption = f"Result of row {at} ({chance_text(outcome.chance)}): {outcome.words or 'anything else'} → {_place_short(outcome)}"
        if outcome.card is None:
            drawn.append(f'<div class="cd"><div class="cap">{escape(caption)} (no card)</div></div>')
        elif outcome.looks:  # items the plan goes on with differently: a card per kind (#1725), the rarer kinds closed
            drawn.append(_look_cards(at, caption, outcome.looks, chance_text))
        else:
            drawn.append(_item(outcome.card, target=outcome.final, caption=caption))
    if any(getattr(outcome, "stage", None) is not None for outcome in row.outcomes):  # a list said by groups (#1664)
        # the heaviest results' cards open, in the list's order; the others, and every card of a rare group, in one closed element
        ranked = sorted(range(len(drawn)), key=lambda at: -row.outcomes[at].chance)
        stage = [getattr(outcome, "stage", None) for outcome in row.outcomes]
        open_ = {at for at in ranked[:SHOWN_CARDS] if stage[at] is None or not stage[at].rare}
        rest = [card for at, card in enumerate(drawn) if at not in open_]
        drawn = [card for at, card in enumerate(drawn) if at in open_]
        if rest:
            drawn.append(f"<details><summary>{escape(_others(len(rest), 'result'))}</summary>{''.join(rest)}</details>")
    elif len(drawn) > SHOWN_CARDS:
        rest = drawn[SHOWN_CARDS - 1 : -1]
        drawn = [*drawn[: SHOWN_CARDS - 1], f"<details><summary>{escape(_others(len(rest), 'result'))}</summary>{''.join(rest)}</details>", drawn[-1]]
    return "".join(drawn)


def _player_section(section, heading: bool) -> str:
    """A section as a player reads it (#1709): "In short" and the finished item, the facts card, the steps with their result cards, and
    what the plan does not cover."""
    top = section.top
    out = [f'<section id="{escape(section.anchor, quote=True)}">']
    if heading:
        out.append(f"<h2>{escape(section.title)}</h2>")
    short = "".join(f"<div>{escape(text)}</div>" for text in top.short)
    steps = "".join(f"<li>{escape(row.short or row.title)}</li>" for row in section.rows)
    out.append(
        '<div class="rw"><div class="go"><b>In short</b>' + short + '<div style="margin-top:6px"><b>What to do</b></div><ol>' + steps + "</ol></div>"
        + _item(section.goal.target, target=True, caption="What you are making (the finished item)")
        + "</div>"
    )
    extra = [field for field in section.goal.fields if field.label not in _TOP_LABELS]
    facts = "".join(
        f'<div class="k">{escape(label)}</div><div class="v ml">' + "".join(f"<div>{escape(line)}</div>" for line in lines) + "</div>"
        for label, lines in top.facts
    )
    cells = "".join("".join(_field(field)) for field in extra)
    from ._route_player import player_text  # the planner's words of a price or rule note, as the facts card says them (one wording)

    full = [
        replace(field, lines=tuple(replace(line, text=player_text(line.text)) for line in field.lines))
        for field in section.goal.fields if field.label in ("Prices", "Approximate inputs")
    ]
    sources = ""
    if full:  # every price's source and depth, and every approximate input, as OR-7 and OR-23 ask: in full, closed by default
        sources = f"<details><summary>{escape(SOURCES_TITLE)}</summary>{_fields(full)}</details>"
    out.append(f'<div class="rw"><div class="cd"><div class="f">{facts}{cells}</div>{sources}</div></div>')
    for row in section.rows:
        out.append('<div class="ar">↓</div>')
        if row.outcomes:
            cards = _outcome_cards(row)
        elif getattr(row, "kinds", ()):  # an imprint or a restore that takes items of several kinds: a card to each (#2058)
            head = f'<div class="cd"><div class="cap">{escape(row.caption)}: {len(row.kinds)} kinds of item, each its card below</div></div>'
            # inside the closed element a card says only which kind it is: its full line is already in sight above (crafter on R17's step 8)
            rest = [_item(kind.card, caption="Kind " + kind.caption.split(", kind ", 1)[-1].split(" (", 1)[0]) for kind in row.kinds if kind.folded]
            told = "the rarer kind" if len(rest) == 1 else f"the {len(rest)} rarer kinds"
            # each rarer kind's line stays in sight, only its card is closed: the later lists name these imprints too (crafter on R17)
            lines = "".join(f'<div class="sd">{escape(kind.caption)}</div>' for kind in row.kinds if kind.folded)
            more = f"{lines}<details><summary>{escape(f'the cards of {told} of step {row.number}')}</summary>{''.join(rest)}</details>" if rest else ""
            cards = head + "".join(_item(kind.card, caption=kind.caption) for kind in row.kinds if not kind.folded) + more
        else:
            cards = _item(row.after, target=row.final, caption=row.caption)
        fields = row.player if row.player is not None else row.fields
        # the step's goal and what it accepts, as the planner records them: not drawn (rule 5), kept for the page's checks (OR-31, OR-18)
        record = "".join(
            f' data-{field.label.lower()}="{escape(chr(10).join(line.text for line in field.lines), quote=True)}"'
            for field in row.fields if field.label in ("Goal", "Accepts")
        )
        out.append(
            f'<div class="rw"><div class="cd" id="{escape(row.anchor, quote=True)}"{record}>'
            f"<h3>{row.number}. {escape(row.title)}</h3>" + _fields(fields) + f'</div><div class="cards">{cards}</div></div>'
        )
    if top.not_covered:
        out.append("<h2>What this plan does not cover</h2><div class=\"cd nc\">" + "".join(f"<div>{escape(line)}</div>" for line in top.not_covered) + "</div>")
    # the planner's proof sentence and every limit stay in the text report and the JSON (OR-13, OR-59): the player's page says them once, in
    # "How sure" and "What this plan does not cover"; the search log (batches, states, groups) reached every one of 22 readers of unseen pages
    out.append("</section>")
    return "".join(out)


def document_title(title: str) -> str:
    """The document's own title (the browser tab): the item and "crafting route", not the heading again, which a reader of the page's
    text met twice in a row (#1747, #1755)."""
    if " (item level" not in title:  # no title `page_title` makes: kept as it is
        return title
    return f"{title.split(' (item level', 1)[0]} crafting route"


def render_page(page) -> str:
    """The whole document for a `Page` of the route view: its title, a nav when there are several sections, the sections."""
    several = len(page.sections) > 1
    nav = ""
    if several:
        nav = "<nav>" + "".join(_link(f"#{section.anchor}", section.title) for section in page.sections) + "</nav>"
    body = "".join(_player_section(section, several) if getattr(section, "top", None) is not None else _section(section, several) for section in page.sections)
    recipe = getattr(page, "recipe", None)
    css = CSS if recipe is None else CSS + RECIPE_CSS
    if recipe is not None:  # the short recipe first, the full plan closed below it; no recipe: the sentence above the open plan (#2094, OR-62)
        from ._route_recipe import FULL_NUMBERS, FULL_PLAN_TITLE, recipe_html

        top = getattr(page.sections[0], "top", None) if page.sections else None
        head = recipe_html(recipe, tuple(top.not_covered) if top is not None and recipe.found else ())
        body = head + (f'<details id="full-plan"><summary>{escape(FULL_PLAN_TITLE)}</summary><div class="sd">{escape(FULL_NUMBERS)}</div>{nav}{body}</details>' if recipe.found else body)
        nav = "" if recipe.found else nav
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{escape(document_title(page.title))}</title>\n<style>\n{css}</style>\n</head>\n<body>\n<main>\n"
        f"<h1>{escape(page.title)}</h1>\n{nav}\n{body}\n</main>\n</body>\n</html>\n"
    )
