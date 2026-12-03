/* The one item card, drawn as the official trade site draws a result (read from the live site through the owner's browser,
   craftview-ref/REFERENCE.md): everything in Fontin SmallCaps; a header band (one line, or two for a named rare/unique) with emblems at
   both ends; blocks of properties, item level and requirements, implicits, explicits, status, split by short centred separators; at the
   left edge of each explicit row its affix tag (P/S + tier; prefix red, suffix blue; a crafted mod keeps its side letter in the crafted
   colour), the mod text centred. Ours, outside the game's format: the green "added by this step" bar and the "рандомный префикс/суффикс"
   rows. One deliberate difference: no line ever wraps, the card widens.
   spec = {rarity, name?, base, emblems?: {left, right} | influences?: [...], fractured?, synthesised?,
           properties?: [{label, value, augmented?}], itemLevel?, requirements?: [{label, value}], enchants?: [text],
           implicits?: [{text}], explicits?: [{side, tier?, text, source?: "crafted"|"fractured"|"essence"|"veiled", added?, junk?}],
           groups?: [{side, heading, lines}], corrupted?, mirrored?, split?, unidentified?, keepOrder?} */
"use strict";
(function () {
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const NAMES = { shaper: "Shaper", elder: "Elder", crusader: "Crusader", redeemer: "Redeemer", hunter: "Hunter", warlord: "Warlord", synthesised: "Synthesised", fractured: "Fractured", searing: "Searing Exarch", tangled: "Eater of Worlds" };
  const emblem = (k, side) => `<span class="ib-emb ib-emb-${side} ib-emb-${k}" title="${esc(NAMES[k] || k)}"></span>`;
  function tagText(x) {
    const letter = x.side === "prefix" ? "P" : x.side === "suffix" ? "S" : "";
    if (!letter) return "";
    if (x.junk) return letter;
    if (x.source === "essence" && !x.tier) return letter + "0"; // the site tags an essence-only mod S0 / P0
    return letter + (x.tier ? String(x.tier).replace(/^T/, "") : "");
  }
  // Fontin maps "≥" to an empty glyph, so the sign is drawn: Fontin's own ">" (raised to sit on the bar, as tall as a digit) over the lower bar of its "=",
  // in font units (1000 per em, ascent 890, descent 210), filled with the text colour, at the text's size and baseline
  const GE = `<svg class="ib-ge" viewBox="0 -890 369 1100" aria-label="≥"><path d="M231 -406C231 -406 211 -391.1 196 -373.1L83 -220.8C83 -220.8 63 -195 40 -185C45 -185 51 -185 55 -185C88 -185 142 -196.9 168 -227.8L301 -384.1C309 -393.1 323 -406 323 -406C323 -406 312 -416 304 -425.9L172 -581.2C144 -612.1 88 -625 55 -625C51 -625 45 -625 40 -625C60 -618 87 -584.2 87 -584.2L198 -436.9C210 -419.9 231 -406 231 -406ZM40 -30C43.1 -31 47.7 -31 53.9 -31C65.4 -31 190.4 -30 208.9 -30C259 -30 313.7 -26 323 -98C313.7 -89 270.6 -90 215.8 -90C179.6 -90 40 -90 40 -94C40 -94 40 -94 40 -94Z"/></svg>`;
  // a single fixed value ("[1]") is not a range: the site's hover shows a bracket after the tag only for a roll range, except on an
  // implicit row, where REFERENCE.md saw "[6]"
  const fixed = (r) => /^\[[\d.]+\]( \[[\d.]+\])*$/.test(r || "");
  // what the trade site shows while the pointer is over a row: the tier's roll range after the tag, the affix name and level at the right
  function hoverParts(x, src) {
    const left = x.range && (src === "" || !fixed(x.range)) ? `<span class="ib-d"> ${esc(x.range)}</span>` : "";
    const lv = x.req_level != null ? `≥${x.req_level}` : "";
    const extra = src === "crafted" ? "Crafted" : src === "fractured" ? "Fractured" : "";
    const inner = [lv, extra].filter(Boolean).join(", ");
    const right = x.affix_name || inner ? `<span class="ib-r"><span class="ib-d">${esc(x.affix_name || "")}${inner ? `${x.affix_name ? " " : ""}(${esc(inner).replace("≥", GE)})` : ""}</span></span>` : "";
    return { left, right };
  }
  function row(x) {
    if (x.junk) return `<div class="ib-mod ib-junk"><span class="ib-tag ib-tag-${x.side}">${tagText(x)}</span>${x.named ? esc(x.named) : (x.side === "prefix" ? "рандомный префикс" : "рандомный суффикс") + (x.tagWord ? " (" + x.tagWord + ")" : "") + (x.maybe ? " или пусто" : "")}</div>`;
    const src = x.source === "crafted" ? "crafted" : x.source === "fractured" ? "fractured" : x.source === "veiled" ? "veiled" : "explicit";
    const text = src === "veiled" ? (x.side === "prefix" ? "Veiled Prefix" : "Veiled Suffix") : x.text;
    const t = tagText(x);
    const hv = hoverParts(x, src);
    const cls = `ib-side-${x.side || "none"}${src === "crafted" ? " ib-is-crafted" : ""}`;
    return `<div class="ib-mod ib-${src} ${cls}${x.inGroup ? " ib-in-group" : ""}${x.added ? " ib-added" : ""}${hv.left || hv.right ? " ib-hv" : ""}">${t || hv.left ? `<span class="ib-tag ib-tag-${x.side}${src === "crafted" ? " ib-tag-crafted" : ""}">${esc(t)}${hv.left}</span>` : ""}<span class="ib-t">${esc(x.shown || text)}</span>${hv.right}</div>`;
  }
  // As in the game, a card has no fixed width: it is as wide as its own widest row, and that row counted with its hover texts shown
  // (mod text centred, the tag with its range at the left, the affix text at the right, at least 12px between them), so a hovered
  // row never overlaps and the card NEVER changes size on hover (neither the site nor the game does). Every card measures itself.
  const GAP = 12;
  CV.itemNeed = function (ib) {
    ib.classList.add("ib-measure");
    const w0 = ib.style.width; ib.style.width = "max-content";
    let n = ib.offsetWidth;
    ib.querySelectorAll(".ib-mod").forEach((row) => {
      const t = row.querySelector(".ib-t"), tag = row.querySelector(".ib-tag"), r = row.querySelector(".ib-r");
      if (!t) return;
      const left = tag ? tag.offsetLeft + tag.offsetWidth : 0;
      const right = r ? row.clientWidth - r.offsetLeft : 0;
      n = Math.max(n, Math.ceil(t.offsetWidth + 2 * (Math.max(left, right) + GAP)) + 2);
    });
    ib.classList.remove("ib-measure"); ib.style.width = w0;
    return n;
  };
  CV.fitItem = function (ib) { const w = CV.itemNeed(ib); ib.style.width = w + "px"; return w; };
  CV.fitItems = function (scope) { (scope || document).querySelectorAll(".ib").forEach((ib) => CV.fitItem(ib)); };
  CV.item = function (spec, opts) {
    opts = opts || {};
    const rar = spec.rarity || "normal";
    const two = (rar === "rare" || rar === "unique") && spec.name;
    let em = spec.emblems;
    if (!em) {
      const list = [];
      if (spec.fractured) list.push("fractured");
      if (spec.synthesised) list.push("synthesised");
      (spec.influences || []).forEach((k) => list.push(k));
      if (list.length) em = { left: list[0], right: list[1] || list[0] };
    }
    const baseText = (spec.synthesised ? "Synthesised " : "") + spec.base;
    const lines = two ? [spec.name, baseText] : [rar === "magic" && spec.name ? spec.name : baseText];
    let h = `<div class="ib ib-${rar}${opts.small ? " ib-small" : ""}${opts.border ? " ib-" + opts.border : ""}">`;
    h += `<div class="ib-head ib-head-${rar} ${two ? "ib-double" : "ib-single"}${em ? " ib-em-" + em.left + (em.right !== em.left ? " ib-em-" + em.right : "") : ""}">${em ? emblem(em.left, "l") : ""}${lines.map((t) => `<div class="ib-hl">${esc(t)}</div>`).join("")}${em ? emblem(em.right, "r") : ""}</div>`;
    const blocks = [];
    const props = (spec.properties || []).map((p) => `<div class="ib-prop">${esc(p.label)}${p.value != null ? `: <span class="${p.augmented ? "ib-aug" : "ib-val"}">${esc(p.value)}</span>` : ""}</div>`).join("");
    if (props) blocks.push(props);
    let lv = "";
    if (spec.itemLevel != null) lv += `<div class="ib-prop">Item Level: <span class="ib-val">${esc(spec.itemLevel)}</span></div>`;
    if (spec.requirements && spec.requirements.length)
      lv += `<div class="ib-prop">Requires ${spec.requirements.map((r) => (r.label === "Level" ? `Level <span class="ib-val">${esc(r.value)}</span>` : `<span class="ib-val">${esc(r.value)}</span> ${esc(r.label)}`)).join(", ")}</div>`;
    if (lv) blocks.push(lv);
    if (spec.enchants && spec.enchants.length) blocks.push(spec.enchants.map((t) => `<div class="ib-mod ib-enchant">${esc(t)}</div>`).join(""));
    if (spec.implicits && spec.implicits.length) blocks.push(spec.implicits.map((x) => {
      const hv = hoverParts(x, "");
      return `<div class="ib-mod ib-implicit ib-side-implicit${hv.left || hv.right ? " ib-hv" : ""}">${hv.left ? `<span class="ib-tag ib-tag-implicit">${hv.left}</span>` : ""}<span class="ib-t">${esc(x.text)}</span>${hv.right}</div>`;
    }).join(""));
    const ex = spec.explicits || [];
    let mods = "";
    // all prefixes, then all suffixes; within a side: fractured, ordinary by tier, the target's group, essence, crafted, then our unwanted rows
    const tierNo = (x) => { const m = /^T?(\d+)/.exec(x.tier || ""); return m ? Number(m[1]) : 99; };
    const rank = (x) => (x.junk ? 5 : x.source === "fractured" ? 0 : x.source === "crafted" ? 4 : x.source === "essence" ? 3 : 1);
    ["prefix", "suffix"].forEach((side) => {
      const list = ex.filter((x) => x.side === side).map((x, i) => ({ x, i })).sort((a, b) => rank(a.x) - rank(b.x) || (rank(a.x) === 1 ? tierNo(a.x) - tierNo(b.x) : 0) || a.i - b.i).map((o) => o.x);
      mods += list.filter((x) => rank(x) <= 1).map(row).join("");
      (spec.groups || []).filter((g) => g.side === side).forEach((g) => (mods += `<div class="ib-group">${esc(g.heading)}</div>` + g.lines.map((x) => row(Object.assign({}, x, { inGroup: true }))).join("")));
      mods += list.filter((x) => rank(x) > 1).map(row).join("");
    });
    mods += ex.filter((x) => x.side !== "prefix" && x.side !== "suffix").map(row).join("");
    if (spec.note) mods += `<div class="ib-group ib-note">${esc(spec.note)}</div>`; // ours: what a step changed that no mod line shows
    if (spec.unidentified) mods += `<div class="ib-corrupted">Unidentified</div>`;
    if (mods) blocks.push(mods);
    const status = [spec.split ? `<div>Split</div>` : "", spec.mirrored ? `<div>Mirrored</div>` : "", spec.corrupted ? `<div class="ib-corrupted">Corrupted</div>` : ""].join("");
    if (status) blocks.push(status);
    h += `<div class="ib-content">${blocks.join(`<div class="ib-sep"></div>`)}</div>`;
    return h + `</div>`;
  };
})();
