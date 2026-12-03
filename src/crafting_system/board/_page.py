"""The board's page: one board and the renderer (`page/`: template, styles, scripts) in one self-contained HTML file (#1818).

The game's fonts and images are not in the repo (their rights are not checked for anything public, #1818): a page built with `fonts` and
`images` folders embeds the files it finds there as base64, the way the scratch pipeline did (`Fontin-Regular.otf`, `Fontin-SmallCaps.otf`,
`CVCyrSerif-Regular.ttf`; the trade site's header bands, separators and emblems as `header-<rarity>-left.png`, ...); without them the page
draws the item card in the browser's own fonts and the renderer's CSS stand-ins."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from ._words import V

PAGE = Path(__file__).resolve().parent / "page"
RARITIES = ("normal", "magic", "rare", "unique")
EMBLEMS = ("fractured", "searing", "tangled", "shaper", "elder", "crusader", "redeemer", "hunter", "warlord", "synthesised")


def _b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode()


def font_css(fonts: Path | None) -> str:
    """The @font-face rules of the fonts found in `fonts` (none without the folder)."""
    if fonts is None or not fonts.is_dir():
        return ""
    css = []
    if (fonts / "Fontin-Regular.otf").is_file() and (fonts / "Fontin-SmallCaps.otf").is_file():
        css.append("/* A font by Jos Buivenga (exljbris) -> www.exljbris.com */\n" + "".join(
            f"@font-face{{font-family:'{family}';src:url(data:font/otf;base64,{_b64(fonts / name)}) format('opentype');font-display:block}}\n"
            for family, name in (("Fontin", "Fontin-Regular.otf"), ("Fontin SmallCaps", "Fontin-SmallCaps.otf"))))
    if (fonts / "CVCyrSerif-Regular.ttf").is_file():
        css.append("/* CV Cyrillic Serif: a subset of Liberation Serif, (c) 2012 Red Hat, Inc., SIL Open Font License 1.1 (renamed as the OFL asks) */\n"
                   f"@font-face{{font-family:'CV Cyrillic Serif';src:url(data:font/ttf;base64,{_b64(fonts / 'CVCyrSerif-Regular.ttf')}) format('truetype');"
                   "font-display:block;unicode-range:U+0400-045F}\n")
    return "".join(css)


def image_css(images: Path | None) -> str:
    """The game's own header bands, separators and emblems for the item card, for each file present in `images`."""
    if images is None or not images.is_dir():
        return ""

    def url(name):
        f = images / name
        return f"url(data:image/png;base64,{_b64(f)})" if f.is_file() else None

    css = []
    for rar in RARITIES:
        for kind, prefix in (("ib-single", f"header-{rar}"), ("ib-double", f"header-double-{rar}")):
            left, middle, right = url(prefix + "-left.png"), url(prefix + "-middle.png"), url(prefix + "-right.png")
            if left and middle and right:
                css.append(f".ib-head-{rar}.{kind}{{background:{left} left top no-repeat,{right} right top no-repeat,{middle} left top repeat-x;filter:none}}"
                           f".ib-head-{rar}.{kind}::before,.ib-head-{rar}.{kind}::after{{display:none}}.ib-head-{rar}.{kind} .ib-hl{{filter:none}}")
        fl, fr, fm = url(f"header-double-{rar}-fractured-left.png"), url(f"header-double-{rar}-fractured-right.png"), url(f"header-double-{rar}-middle.png")
        if fl and fr and fm:
            css.append(f".ib-head-{rar}.ib-double.ib-em-fractured{{background:{fl} left top no-repeat,{fr} right top no-repeat,{fm} left top repeat-x}}"
                       f".ib-head-{rar}.ib-double.ib-em-fractured .ib-emb-fractured{{display:none}}")
        sep = url(f"separator-{rar}.png")
        if sep:
            css.append(f".ib-{rar} .ib-sep{{background:{sep} center top no-repeat;height:8px}}")
    for k in EMBLEMS:
        u = url(f"{k}-symbol.png")
        if u:
            css.append(f".ib-emb-{k}{{background:{u} center/contain no-repeat;box-shadow:none;width:26px;height:54px;margin-top:-27px;border-radius:0}}"
                       f".ib-emb-{k}::after{{display:none}}")
    return "\n".join(css)


def board_page(board: dict, craft: str, fonts: Path | None = None, images: Path | None = None) -> str:
    """The page of one board, named `craft`: the template with the styles, the scripts, the board and the vocabulary in it."""
    read = lambda name: (PAGE / name).read_text(encoding="utf-8")  # noqa: E731
    css = font_css(fonts) + "\n".join(read(f) for f in ("common.css", "item.css", "board.css")) + "\n" + image_css(images)
    js = "\n".join(read(f) for f in ("common.js", "item.js", "board.js"))
    blob = json.dumps({craft: board}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    blob += ";const VOCAB = " + json.dumps(V, ensure_ascii=False).replace("</", "<\\/")
    return read("template.html").replace("__TITLE__", craft).replace("__CSS__", css).replace("__JS__", js.replace("</script", "<\\/script")).replace("__DATA__", blob)
