/* craftboard renderer: draws ONE board.json ("craftboard/1", ../../SCHEMA.md) and nothing else. Every word on the board comes from
   board.json; the renderer adds numbers (chances, prices), glyphs and the item card's own format (src/item.js).
   Layout: a grid of cells, one per item the model draws, at the model's row and column (layout_hints; a general fallback when a hint
   is absent). A cell is the item card, under it its step (action name, price) and the step's outcomes as a vertical table, one row
   each: glyph · chance · what happened · → card number (and the item's name when the model gives one). A line is drawn only from an
   outcome's own row to a card one row down and at most one column aside (at most 3 per step, the model's choice when it gives one);
   it runs right of the table, down the gutter of its own column, along the gap above the target row, into the card. Every other
   destination is the number: pointing lights the target, a click moves the view to it and flashes it; the target shows "← N". */
"use strict";
(function () {
  const go = function () {
  const craft = CV.craftId();
  const B = DATA[craft];
  const items = {}; (B.items || []).forEach((it) => (items[it.id] = it));
  const itemOf = (id) => (items[id].item || items[id]); // SCHEMA: the item's own fields; the hand samples: under .item
  const STAGES = B.kind === "stages"; // a stage board: a card is a stage, under it its rule table, one step per rule (SCHEMA "Stage boards")
  const stepOn = {}, stepsOn = {}; (B.steps || []).forEach((st) => { stepOn[st.on] = stepOn[st.on] || st; (stepsOn[st.on] = stepsOn[st.on] || []).push(st); });
  const outsOf = (id) => (stepsOn[id] || []).flatMap((st) => st.outcomes || []); // every outcome row under a card (all its rules)
  const foldedOf = (id) => (stepsOn[id] || []).some((st) => st.folded && st.folded.chance);
  const H = B.layout || B.layout_hints || {};
  const V = B.vocab || (typeof VOCAB !== "undefined" ? VOCAB : {}) || {};
  const missing = new Set(); // vocabulary keys the board asked for and did not find (the gates report them)
  // the model's vocabulary (model/vocab.ru.json): nested, looked up by a dotted key ("op.add", "class.next", "proof.best_found")
  const voc = (k) => { let t = V; for (const p of k.split(".")) t = t != null && typeof t === "object" ? t[p] : undefined; if (t == null || typeof t === "object") { missing.add(k); return ""; } return String(t); };
  // ---------- numbers ----------
  const sig = (x) => { if (x == null || isNaN(x)) return "—"; if (x === 0) return "0"; const p = Math.pow(10, Math.floor(Math.log10(Math.abs(x))) - 1); return CV.num(Math.round(x / p) * p, p < 1 ? Math.max(0, -Math.round(Math.log10(p))) : 0); };
  // one rounding rule for every percent and price, the same as the text dump's (model/dump.py pct, money)
  // one rounding rule for every figure (dump.py hu): half up on the decimal value, so 1.65 is 1,7 on every step (binary floats round 1.65 down)
  const hu = (x, d) => Math.floor(x * 10 ** d + 0.5 + 1e-9) / 10 ** d;
  const fx = (x, d) => hu(x, d).toFixed(d).replace(".", ",");
  const pc = (p) => { if (p >= 1 - 1e-9) return "100%"; if (p < 0.0001) return "<0,01%"; const x = p * 100; let s = x >= 1 ? fx(x, 1) : fx(x, 2); if (s.endsWith(",0")) s = s.slice(0, -2); if (s === "100") s = "99,9"; return s + "%"; };
  const cents = (c) => c.toFixed(2).replace(".", ",").replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " c"; // the craft's whole cost to the cent (2026-11-30)
  const money = (c) => { if (c == null) return ""; if (c < 0.005) return "0 c"; c = c < 10 ? hu(c, 2) : hu(c, 0); const s = c >= 100 ? Math.round(c).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ") : c >= 10 ? fx(c, 0) : fx(c, 2); return s + " c"; };
  const GLYPH = new Proxy({}, { get: (o, cls) => (cls === "folded" ? "…" : cls === "lost" ? voc("class.rebuy") : voc("class." + String(cls))) }); // the class marks of the vocabulary
  const OUT = (st) => st.outcomes || [];
  const rname = (r) => (r ? r.name || r.text || "" : "");
  // an unwanted row ("any mod"): the vocabulary's words for one or several
  const anyWords = (n) => (n > 1 ? n + " " + voc("any_row.many") : voc("any_row.one"));
  // one change in words: the op's word, then what it is about (a row's game text, rows got by a reroll, a rarity)
  function changeWords(c) {
    const n = c.count || 1, row = c.row;
    switch (c.op) {
      case "reroll": return (c.got || []).length ? voc("op.reroll_got") + " " + c.got.map(rname).join(" + ") : voc("op.reroll_none");
      case "buy": return voc("op.buy");
      case "rarity": return voc("op.rarity") + " " + voc("rarity." + c.value);
      case "unveil": return voc("op.unveil") + " " + (c.got || []).map(rname).join(", ");
      case "imprint": case "restore": case "rebuy": return voc("op." + c.op);
      default: return voc("op." + c.op) + (row ? " " + (row.any ? anyWords(n) : rname(row)) : "");
    }
  }
  // an outcome's words: its changes joined; "again" and an empty rebuy by the destination's word
  const words = (o) => {
    if (o.words) return o.words; // an empty string from the model means "use the destination word"
    if (!(o.change || []).length) return o.class === "again" ? voc("dest.again") : o.class === "rebuy" ? voc("dest.rebuy") : o.class === "goal" ? voc("dest.goal") : "";
    return o.change.map(changeWords).filter(Boolean).join(", ");
  };
  const stepName = (a) => a.game_name || (a.kind ? voc("action." + a.kind) : "");
  // drop the duplicated OUT helper below (kept for the samples' shape)
  const priceOf = (a) => (a.price_each_chaos != null ? a.price_each_chaos : a.price_each);

  // ---------- which items are drawn, at which row and column ----------
  const startId = (B.items.find((i) => i.kind === "buy") || B.items.find((i) => i.kind === "start" || i.start) || B.items[0]).id;
  const isItem = (to) => typeof to === "string" && !!items[to];
  // rows: the model's rank (forward = down); equal ranks share a row; rows are numbered densely in rank order
  const rankH = H.order || H.rank || H.rows || null;
  const rowOf = {}, colOf = Object.assign({}, H.columns || {});
  if (rankH) {
    // rows keep the model's rank order inside each column and put an own card right under the step that draws it (when that step
    // ranks above it), so forward is always down and nothing waits a row for an item of another column
    const ownParent = {};
    (B.steps || []).forEach((st) => ((H.own_cards || {})[st.id] || OUT(st).filter((o) => o.own_card || (STAGES && o.class === "next")).map((o) => o.to)).forEach((to) => { if (rankH[to] > rankH[st.on] && !ownParent[to]) ownParent[to] = st.on; }));
    const lastInCol = {};
    // a step whose every row goes to one card (G10): that card is ranked right after the card of the step, so it sits straight below it
    const rk = Object.assign({}, rankH);
    const keys = Object.keys(rankH).filter((k) => items[k] && items[k].kind !== "goal");
    keys.slice().sort((a, b) => rk[a] - rk[b]).forEach((k, i) => (rk[k] = rk[k] + i * 1e-7)); // equal ranks: a fixed order, so a card can go between
    for (let pass = 0; pass < (STAGES ? 0 : 50); pass++) { // until stable: chains of single nexts stack straight down (a stage board: the model's tree order does it)
      let moved = false;
      keys.slice().sort((a, b) => rk[a] - rk[b]).forEach((k) => {
        const st = stepOn[k]; if (!st || foldedOf(k)) return;
        const to = [...new Set(outsOf(k).filter((o) => o.class !== "again").map((o) => o.to))];
        const c = to[0];
        if (to.length !== 1 || !isItem(c) || rk[c] == null || rk[c] <= rk[k] || (H.parent && !(stepsOn[k] || [st]).some((x) => H.parent[c] === x.id))) return; // only the card it hangs off pulls it
        const above = keys.filter((x) => x !== c && rk[x] > rk[k]).map((x) => rk[x]);
        const next = above.length ? Math.min(...above) : rk[k] + 1;
        if (rk[c] <= next) return; // already right after it
        const nr = rk[k] + (next - rk[k]) / 2;
        // another card that leads into it and ranks later reaches it by its number only (a line never runs up), so it does not hold it back
        rk[c] = nr; moved = true;
      });
      if (!moved) break;
    }
    Object.keys(rankH).filter((k) => items[k] && items[k].kind !== "goal").sort((a, b) => rk[a] - rk[b]).forEach((k) => {
      const c = colOf[k] || 0; let r = 0;
      if (lastInCol[c] != null) r = Math.max(r, rowOf[lastInCol[c]] + 1);
      if (ownParent[k] && rowOf[ownParent[k]] != null) r = Math.max(r, rowOf[ownParent[k]] + 1);
      rowOf[k] = r; lastInCol[c] = k;
    });
  }
  const drawnIds = rankH ? Object.keys(rankH).filter((k) => items[k] && items[k].kind !== "goal") : null;
  if (!rankH) { // fallback: depth from the start over forward ("next") outcomes, then any outcome; forward always goes down
    const q = [startId]; rowOf[startId] = 0;
    for (let i = 0; i < q.length; i++) outsOf(q[i]).filter((o) => o.class === "next" || o.class === "goal").sort((a, b) => b.chance - a.chance)
      .forEach((o) => { if (isItem(o.to) && rowOf[o.to] == null) { rowOf[o.to] = rowOf[q[i]] + 1; q.push(o.to); } });
    for (let i = 0; i < q.length; i++) outsOf(q[i]).forEach((o) => { if (isItem(o.to) && rowOf[o.to] == null) { rowOf[o.to] = rowOf[q[i]] + 1; q.push(o.to); } });
  }
  const drawn = (drawnIds || Object.keys(rowOf)).filter((id) => items[id] && rowOf[id] != null);
  const spine = H.spine ? H.spine.map((x) => (items[x] ? x : (B.steps.find((s) => s.id === x) || {}).on)).filter(Boolean) : (() => {
    const sp = [startId]; let cur = startId;
    for (let g = 0; g < 200; g++) { const o = outsOf(cur).filter((o) => o.class === "next" && isItem(o.to) && rowOf[o.to] > rowOf[cur]).sort((a, b) => b.chance - a.chance)[0]; if (!o) break; sp.push(o.to); cur = o.to; }
    return sp; })();
  if (!H.columns) { // fallback: the spine in column 0; every other item beside the item it comes from, in the nearest free column
    const taken = {}; const take = (id, c) => { colOf[id] = c; taken[rowOf[id] + ":" + c] = 1; };
    spine.forEach((id) => take(id, 0));
    const parentOf = {};
    drawn.forEach((id) => outsOf(id).forEach((o) => { if (isItem(o.to) && rowOf[o.to] === rowOf[id] + 1 && (!parentOf[o.to] || o.chance > parentOf[o.to].p)) parentOf[o.to] = { id, p: o.chance }; }));
    drawn.slice().sort((a, b) => rowOf[a] - rowOf[b] || (items[b].flow_per_craft || 0) - (items[a].flow_per_craft || 0)).forEach((id) => {
      if (colOf[id] != null) return;
      const pc0 = parentOf[id] && colOf[parentOf[id].id] != null ? colOf[parentOf[id].id] : 0;
      for (let k = 0; k < 99; k++) { const c = pc0 + (k === 0 ? 0 : k % 2 ? (k + 1) / 2 : -k / 2); if (!taken[rowOf[id] + ":" + c]) { take(id, c); break; } }
    });
  }
  // numbers: the model's, else reading order (row, then column)
  const numOf = Object.assign({}, H.numbers || {});
  drawn.forEach((id) => { if (items[id].n != null) numOf[id] = items[id].n; });
  if (!drawn.every((id) => numOf[id] != null)) drawn.slice().sort((a, b) => rowOf[a] - rowOf[b] || colOf[a] - colOf[b]).forEach((id, i) => (numOf[id] = i + 1));
  const isDrawn = new Set(drawn);

  // ---------- the item card (src/item.js), from a model Item ----------
  const SRC = { fractured: "fractured", crafted: "crafted", metamod: "crafted", essence: "essence", veiled: "veiled" };
  const tagOf = (r) => { const t = r.tier ? (typeof r.tier === "object" ? r.tier.tag : r.tier) : r.tier_tag; if (!t) return "";
    if (t === "below") return "↓"; if (t === "any") return ""; if (t === "essence") return "0"; // the trade site tags an essence-only mod P0/S0
    return String(t).replace(/^[PS]/, "").replace(/^T/, "").replace(/-T/, "-"); };
  const exOf = (r, side) => ({ side: side || r.side, tier: tagOf(r), text: r.label_text || r.text, shown: r.shown || (r.source === "unveiled" ? r.text + " (" + voc("source.unveiled") + ")" : undefined), source: SRC[r.source] || undefined, range: r.range, affix_name: r.affix_name, req_level: r.req_level });
  function card(it, opts) {
    const spec = { rarity: (it.rarity || "normal").toLowerCase(), base: it.base, influences: (it.influences || []).map((x) => String(x).toLowerCase()), properties: [] };
    (it.properties || []).forEach((p) => { const lv = /^item level (\d+)/i.exec(p); if (lv) spec.itemLevel = lv[1]; else if (/^corrupted$/i.test(p)) spec.corrupted = true; else spec.properties.push({ label: p }); });
    if (it.item_level != null) spec.itemLevel = it.item_level;
    spec.implicits = (it.implicits || []).map((m) => ({ text: m.text, range: m.range, affix_name: m.affix_name, req_level: m.req_level }));
    spec.explicits = [];
    const rowsIn = it.rows || [].concat(it.prefixes || [], it.suffixes || []);
    rowsIn.forEach((r) => {
      const side = r.side;
      // "any mod": a filled unwanted slot (the card's unwanted row); "empty": an open slot, no row; "any mod or empty": not known, no row
      const nm = (junk) => (r.tell ? voc("any_row.tell").replace("{junk}", junk).replace("{t}", r.tell) : r.named ? voc(r.named_all ? "any_row.named" : "any_row.named_or").replace("{t}", r.named).replace("{junk}", junk) : ""); // a mod the step's title names
      if (r.named_want) { spec.explicits.push(Object.assign(exOf(r.named_want, side), { shown: r.shown })); return; } // B1: a target mod a step names is the wanted row ("или пусто" where items may lack it)
      if (r.text === "any mod") { const tw = r.tag ? voc("junk_tag." + r.tag) : ""; spec.explicits.push({ side, junk: true, tagWord: tw, named: nm(voc("any_row." + side) + (tw ? " (" + tw + ")" : "")) }); return; }
      // "any mod or empty": a slot a reroll card leaves open (some items it stands for hold an unwanted mod there, others do not)
      if (r.text === "any mod or empty") { if (!(opts && opts.border === "goal") || it.finished_rows) spec.explicits.push({ side, junk: true, maybe: true, named: nm(voc("any_row." + side) + " " + voc("any_row.or_empty")) }); return; } // the target: what else it holds does not matter
      if (r.text === "empty") { if (!(opts && opts.border === "goal") || it.finished_rows) spec.explicits.push({ side, junk: true, named: voc("any_row.empty_slot") }); return; } // an open slot is its own row (owner: every slot a row)
      if (r.any) return;
      spec.explicits.push(exOf(r, side));
    });
    ["prefix", "suffix"].forEach((side) => { for (let i = 0; i < ((it.junk || {})[side] || 0); i++) spec.explicits.push({ side, junk: true }); });
    spec.groups = (it.groups_window ? [] : it.groups || []).map((g) => ({ side: g.side, heading: g.heading, lines: (g.rows || []).map((r) => exOf(r, r.side || g.side)) }));
    spec.fractured = spec.explicits.some((x) => x.source === "fractured");
    return CV.item(spec, opts || {});
  }

  // ---------- DOM ----------
  const els = {};
  const world = document.createElement("div");
  world.id = "world";
  const add = (id, cls, html, kind) => { const el = document.createElement("div"); el.className = cls; el.dataset.id = id; el.innerHTML = html; world.appendChild(el); return (els[id] = { id, el, kind, x: 0, y: 0, w: 0, h: 0 }); };
  const label = (to) => (to === "goal" ? "✓" : numOf[to] != null ? String(numOf[to]) : "");
  add("G", "cell goal", `<div class="gh"><span class="tot">${cents(B.mean_chaos)}${STAGES ? " " + CV.esc(voc("stage.per_craft")) : ""}</span><span class="pchip">${CV.esc((B.proof || {}).words || voc("proof." + ((B.proof || {}).status || "")))}</span></div><div class="cardbox"${B.target.groups_window ? ' data-open="goal"' : ""}>${card(B.target, { border: "goal" })}</div>`, "goal");
  const buyStep = (B.steps || []).find((s) => s.on == null);
  const buyHome = buyStep ? (OUT(buyStep).filter((o) => isItem(o.to) && isDrawn.has(o.to)).sort((a, b) => b.chance - a.chance)[0] || {}).to : null;
  if (!STAGES && B.summary) { // rule 3 (owner 2026-11-25): the whole craft's mean cost, actions and dearest steps, beside the goal
    const S = B.summary, cols = V.summary ? V.summary.cols : [];
    const row = (r) => `<tr${r.step ? ` data-open="${CV.esc(r.step)}"` : ` data-open="summary"`}><td class="num">${r.n != null ? r.n : r.folded ? "…" : CV.esc(voc("summary.buy"))}</td><td>${CV.esc(r.title)}</td><td class="num">×${sig(r.uses)}</td><td class="num">${money(r.cost)}</td></tr>`;
    add("S", "cell summary", `<div class="sumcard"><div class="sh">${CV.esc(voc("summary.title"))}</div><div class="sn"><b>${cents(S.mean)}</b>${S.divine_rate ? " (≈ " + Math.round(S.mean / S.divine_rate).toLocaleString("ru-RU") + " Divine по " + S.divine_rate.toFixed(1).replace(".", ",") + " c)" : ""} · ≈ ${CV.num(Math.round(S.actions), 0)} ${CV.esc(voc("summary.actions"))}</div>${(S.head || []).map((h) => `<div class="sn shead">${CV.esc(h)}</div>`).join("")}<table class="t stab"><tr>${cols.map((c) => `<th>${CV.esc(c)}</th>`).join("")}</tr>` + S.rows.slice(0, S.shown).map(row).join("") + (S.rest ? `<tr data-open="summary" class="srest"><td></td><td>${CV.esc(S.rest.words)}</td><td class="num">×${sig(S.rest.uses)}</td><td class="num">${money(S.rest.cost)}</td></tr>` : "") + `</table></div>`, "summary");
  }
  drawn.forEach((id) => {
    const it = items[id], st = stepOn[id];
    const buy0 = (B.steps || []).find((s) => s.on == null), buySt = !STAGES && buy0 && buyHome === id ? buy0 : null; // the buy: a step with no card above it (model), drawn over the card it most often leads to
    let h = (buySt ? `<div class="pill buy" data-step="${CV.esc(buySt.id)}"><b>${CV.esc(buySt.title || stepName(buySt.action || {}))}</b><span class="pn">${priceOf(buySt.action || {}) >= 10 ? cents(priceOf(buySt.action || {})) : money(priceOf(buySt.action || {}))}</span></div>` + (OUT(buySt).length > 1 || (buySt.folded && buySt.folded.chance) ? outList(buySt, "b:", "blist") : "") : "") + `<div class="head"><span class="cap"></span><span class="from"></span></div><div class="cardbox"><span class="bd">${numOf[id]}</span>${card(itemOf(id))}</div>` + (it.imprint_names || []).map((nm) => `<div class="imp">${CV.esc(voc("card.imprint"))}: ${CV.esc(nm)}</div>`).join("");
    if (STAGES) { // the stage card: what varies inside the stage in one line, the stage's totals, then its rule table (board rows)
      if (it.start && B.buy) h = h.replace(`<div class="cardbox">`, `<div class="pill buy" data-step="buy"><b>${CV.esc(B.buy.title)}</b><span class="pn">${B.buy.price >= 10 ? cents(B.buy.price) : money(B.buy.price)}</span></div>` + `<div class="buyrows">` + outList({ id: "buy", outcomes: B.buy.outcomes || [], folded: B.buy.folded }, "b:") + `</div><div class="cardbox">`);
      if (it.fold_words) h += `<div class="snote sfold">${CV.esc(it.fold_words)}</div>`;
      h += `<div class="snote ssum">${CV.esc(it.summary || "")}</div>${it.usually_words ? `<div class="snote susu">${CV.esc(it.usually_words)}</div>` : ""}<div class="snote stot" data-open="stage:${CV.esc(id)}">${CV.esc(it.totals_words || "")}</div>`;
      const byId = {}; (stepsOn[id] || []).forEach((x) => (byId[x.id] = x));
      (it.board_rows || []).forEach((br) => {
        if (br.small) { h += `<div class="olist"><div class="orow c-folded small" data-open="stage:${CV.esc(id)}"><span class="om">${GLYPH.folded}</span><span class="op">${pc(br.share)}</span><span class="ot">${CV.esc(br.words)} · ${CV.esc(voc("stage.in_window"))}</span><span></span></div></div>`; return; }
        if (br.compact) { const rc = byId[br.compact]; if (!rc) return; h += `<div class="pill rule compact" data-step="${CV.esc(rc.id)}"><b>${rc.rule}. (${CV.esc(voc("stage.rare_rule"))}, ${pc(rc.share)}) ${CV.esc(rc.rule_words)} → ${CV.esc(rc.title || stepName(rc.action || {}))}</b><span class="pn">${money(priceOf(rc.action || {}))}</span></div>`; return; }
        const rs = byId[br.step]; if (!rs) return; const a = rs.action || {};
        h += `<div class="pill rule" data-step="${CV.esc(rs.id)}"><b>${rs.rule}. ${CV.esc(rs.rule_words)} → ${CV.esc(rs.title || stepName(a))}</b><span class="pn">${money(priceOf(a))} · ${pc(rs.share)}</span></div>`;
        h += outList(rs, rs.rule + ":");
      });
    } else if (st) {
      const a = st.action || {};
      h += `<div class="pill" data-step="${CV.esc(st.id)}"><b>${CV.esc(st.title || stepName(a))}</b>${priceOf(a) != null ? `<span class="pn">${money(priceOf(a))}</span>` : ""}</div>`;
      // a step's notes (what it keeps, what a bench craft blocks) live in its window only (owner 2026-11-25, rule 2)
      h += outList(st, "");
    }
    add(id, "cell", h, "cell");
  });
  function outList(st, pre, cls0) { // a step's outcomes as a vertical table; row ids `pre + i` (a stage card holds several steps)
      let h = "";
      const rows = OUT(st).map((o, i) => ({ o, i })).sort((a, b) => (STAGES ? ord(a.o) - ord(b.o) : 0) || b.o.chance - a.o.chance); // the flat board: likeliest first (H)
      h += `<div class="${cls0 || "olist"}">` + rows.map(({ o, i }) => {
        const cls = o.class || "next", to = o.to;
        const target = cls === "again" ? null : cls === "rebuy" ? startId : isItem(to) && isDrawn.has(to) ? to : to === "goal" ? "G" : null; // "again" stays on this card: no number
        const nm = o.label || ""; // the model's jump name (words.jump_label)
        const rareRow = STAGES && o.rare;
        const badge = target && !rareRow ? `<b class="ob" data-go="${target}">${label(cls === "rebuy" ? startId : to)}</b>` : `<span></span>`;
        const wds = cls === "rebuy" ? [words(o), voc("dest.rebuy")].filter(Boolean).join(" · ") : cls === "again" && o.words ? (STAGES ? o.words : o.words + " · " + voc("dest.again")) : words(o);
        return `<div class="orow c-${cls}" data-o="${pre}${i}"${rareRow ? ` data-open="rare"` : target ? ` data-go="${target}"` : ""}><span class="om">${GLYPH[o.glyph || cls] || ""}</span><span class="op">${pc(o.chance)}</span><span class="ot">${CV.esc(wds)}${rareRow ? " · " + CV.esc(o.mark || "") : ""}${o.main ? ` <span class="main">${CV.esc(o.main_words || "")}</span>` : ""}${nm ? ` <span class="on">${CV.esc(nm)}</span>` : ""}</span>${badge}</div>`;
      }).join("");
      if (st.folded && st.folded.chance > 0) {
        const fl = st.folded.lines !== undefined ? st.folded.lines : [{ chance: st.folded.chance, words: voc("folded") }];
        fl.forEach((ln, j) => { const last = j === fl.length - 1; h += `<div class="orow c-folded" data-open="${CV.esc(st.id)}"><span class="om">${GLYPH.folded}</span><span class="op">${pc(ln.chance)}</span><span class="ot">${CV.esc(ln.words)}${last && st.folded.cost_per_craft >= 0.005 ? " · ≈ " + money(st.folded.cost_per_craft) + " " + voc("fold.cost") : ""}</span><span></span></div>`; });
      }
      h += `</div>`;
      return h;
  }
  function ord(o) { return { goal: 0, next: 1, back: 2, worse: 2, lost: 3, rebuy: 3, again: 4 }[o.class] ?? 5; } // the model's own order (SCHEMA: goal, next, back, rebuy, again)

  document.body.innerHTML = `<div class="top"><span class="crafts">${CV.crafts.map((k) => `<a href="#${k}" class="${k === craft ? "on" : ""}" onclick="setTimeout(()=>location.reload(),0)">${k}</a>`).join("")}</span><span class="legend">${["goal", "next", "back", "back_part", "rebuy", "again"].map((k) => `<b>${CV.esc(voc("class." + k))}</b> ${CV.esc(voc("legend_short." + (STAGES && k === "again" ? "again_stage" : k)))}`).join(" ")}</span><span class="sp"></span>${STAGES && (B.stages_folded || []).length ? `<button id="d-rare">${CV.esc(voc("stage.rare_button").replace("{n}", B.stages_folded.length))}</button>` : ""}<button id="d-fit">⤢</button><button onclick="CV.theme()">◐</button></div><div class="legend2">${CV.esc(voc("legend_marks"))}${B.legend_text ? " · " + CV.esc(B.legend_text) : ""}</div>${B.shown_words ? `<div class="legend2 shown">${CV.esc(B.shown_words)}</div>` : ""}
    <div id="board"><svg id="edges" xmlns="http://www.w3.org/2000/svg"></svg><canvas id="mini" width="160" height="200"></canvas><button id="mini-btn">▦</button></div>`;
  const board = document.getElementById("board");
  board.insertBefore(world, board.firstChild);
  const svg = document.getElementById("edges");
  world.appendChild(svg);
  // each card as wide as its own widest row with its hover texts (item.js): never changes size on hover
  // the cards of one column are as wide as its widest card, so a line from a step to the card under it runs straight down
  const need = {}, colNeed = {}; Object.values(els).forEach((e) => { const ib = e.el.querySelector(".ib"); if (ib) { need[e.id] = CV.itemNeed(ib); if (isDrawn.has(e.id)) colNeed[colOf[e.id]] = Math.max(colNeed[colOf[e.id]] || 0, need[e.id]); } });
  Object.values(els).forEach((e) => { const ib = e.el.querySelector(".ib"); if (ib) { const w = isDrawn.has(e.id) ? colNeed[colOf[e.id]] : need[e.id]; ib.style.width = w + "px"; e.el.querySelector(".cardbox").style.width = w + "px";
    const hd = e.el.querySelector(".head"); if (hd) { hd.style.width = w + "px"; hd.style.minWidth = "0"; }
    e.el.querySelectorAll(".pill, .snote, .olist, .blist, .imp").forEach((x) => { x.style.width = w + "px"; }); } }); // nothing under a card is wider than it // the head row (caption, "← N") is as wide as the card

  const TRACK0 = 7;
  // ---------- lines: from an outcome's row to a card one row down, at most one column aside; at most 3 per step ----------
  const lines = [];
  drawn.forEach((id) => {
    const st = stepOn[id]; if (!st) return; const sts = stepsOn[id];
    // a line runs to the next row (this column or a neighbour), or straight down this column over empty rows to the next card in it
    const clearBelow = (b) => colOf[b] === colOf[id] && rowOf[b] > rowOf[id] && !drawn.some((x) => x !== id && x !== b && colOf[x] === colOf[id] && rowOf[x] > rowOf[id] && rowOf[x] < rowOf[b]);
    const spineIn = (o) => !(STAGES && spine.includes(o.to) && spine[spine.indexOf(o.to) - 1] !== id); // a spine stage is entered by a line only from the spine stage above it (others: its number)
    // a stage board's lines run forward in the model's tree order only (no cycle of lines, so every line's card can sit below its source)
    const fwd = (o) => !(STAGES && rankH && rankH[o.to] != null && rankH[id] != null && rankH[o.to] <= rankH[id]);
    // a sure move (every row of the rule goes to one card) to a card further down its own column runs past the cards between in the
    // column's outer gutter (a stage with two sure moves: both straight below it, G10)
    const sureTo = (s) => { const t = [...new Set(OUT(s).filter((o) => o.class !== "again").map((o) => o.to))]; return t.length === 1 && !(s.folded && s.folded.chance) ? t[0] : null; };
    const passBelow = (o, s) => STAGES && colOf[o.to] === colOf[id] && rowOf[o.to] > rowOf[id] && sureTo(s) === o.to && H.parent && H.parent[o.to] === s.id;
    const want = (o, s) => isItem(o.to) && isDrawn.has(o.to) && o.to !== id && !(STAGES && o.to === startId) && spineIn(o) && fwd(o) && ((rowOf[o.to] === rowOf[id] + 1 && Math.abs(colOf[o.to] - colOf[id]) <= 1) || clearBelow(o.to) || passBelow(o, s)) && o.class !== "again";
    const own = H.own_cards && H.own_cards[st.id] ? new Set(H.own_cards[st.id]) : null;
    const isOwn = (o) => (o.own_card != null ? o.own_card : own ? own.has(o.to) : true);
    let pick = sts.filter((s) => !s.small_print).flatMap((s, k) => OUT(s).map((o, i) => ({ o, s, i: (STAGES ? s.rule + ":" : "") + i, ord: k * 1000 + i, w: o.chance * (STAGES ? s.uses_per_craft || 0 : 1) }))).filter(({ o, s }) => want(o, s) && isOwn(o));
    if (STAGES) { const best = {}; pick.forEach((p) => { const b = best[p.o.to]; if (!b || (p.o.main && !b.o.main) || (p.w > b.w && !b.o.main)) best[p.o.to] = p; }); pick = Object.values(best); } // one line per destination card: from the main way's row, else the row most crafts take
    const spNext = (o) => spine.includes(id) && spine[spine.indexOf(id) + 1] === o.to; // the spine's own line first (G11)
    pick = pick.sort((a, b) => spNext(b.o) - spNext(a.o) || b.w - a.w).slice(0, 3);
    pick.forEach(({ o, s, i, ord }) => lines.push({ a: id, b: o.to, oi: i, ord, o, pass: !clearBelow(o.to) && !(rowOf[o.to] === rowOf[id] + 1 && Math.abs(colOf[o.to] - colOf[id]) <= 1) }));
  });
  const lineInto = {}; lines.forEach((L) => (lineInto[L.b] = lineInto[L.b] || []).push(L));
  // the caption over a card: the words of the outcome whose line enters it (the likeliest when several do)
  // no caption over a card (owner 2026-11-25, rule 1: nothing beside the item describes it; the row that leads here says what happened)
  const ROWGAP0 = 30, CAPH = 18, TRACK = 7, GUT0 = 28;
  const psOf = (id) => (H.parent && H.parent[id] ? (B.steps.find((x) => x.id === H.parent[id]) || {}).on : null);
  let inL, inR, cols, rows, colW, gut, rowH, gap, gutL, colX, colBottom, into, eff;
  const arrange = () => {
  drawn.forEach((id) => (els[id].placed = false));
  { const byL = {}; lines.forEach((L) => (byL[L.a] = byL[L.a] || []).push(L)); Object.values(byL).forEach((Ls) => Ls.sort((x, y) => (x.ord ?? x.oi) - (y.ord ?? y.oi)).forEach((L, i) => (L.track = Ls.length - 1 - i))); }
  lines.forEach((L) => { if (colOf[L.a] !== colOf[L.b] || L.pass) return; const sw = els[L.a].el.querySelector(".olist").offsetWidth, tw = els[L.b].el.querySelector(".cardbox").offsetWidth;
    const sx = sw + 8 + TRACK0 * L.track; if (sx >= 14 && sx <= tw - 14) L.sx = sx; });
  // which side a line enters its card by: from a column to the left at the card's left part, else at its right part
  inL = {}; inR = {};
  lines.forEach((L) => { L.left = colOf[L.a] < colOf[L.b]; L.bi = L.left ? (inL[L.b] = (inL[L.b] || 0) + 1) : (inR[L.b] = (inR[L.b] || 0) + 1); });
  Object.keys(lineInto).forEach((b) => { const hd = els[b].el.querySelector(".head");
    const tw = els[b].el.querySelector(".cardbox").offsetWidth, st = Math.max(0, ...lineInto[b].filter((L) => L.sx != null).map((L) => tw - L.sx + 8));
    hd.style.paddingLeft = (14 + 10 * (inL[b] || 0) + 6) + "px"; hd.style.paddingRight = Math.max(st, inR[b] ? 14 + 10 * inR[b] + 4 : 6) + "px"; });
  // "← N": where else a card is reached from (every outcome that names it but does not enter it by a line)
  // "← N": the cards a craft comes back here from (the model's returns_from): one card by its number, several by their count
  const plural = (n) => { const m10 = n % 10, m100 = n % 100; return voc(m10 === 1 && m100 !== 11 ? "card.cards_one" : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? "card.cards_few" : "card.cards_many"); };
  drawn.forEach((b) => { const rf = items[b].returns_from; if (!rf || !rf.count) return; const f = els[b].el.querySelector(".from");
    // the model's numbers of the steps that lead here, each a link to its card, the rest as the model's "и ещё N" (agent 8, C1)
    const ons = (rf.steps || []).map((sid) => (B.steps.find((s) => s.id === sid) || {}).on).filter((x) => x && isDrawn.has(x));
    const more = (rf.words || "").match(/ и ещё \d+$/);
    f.innerHTML = `<span class="f1"><i>←</i> ${ons.slice(0, 6).map((x) => `<b data-go="${x}">${numOf[x]}</b>`).join(", ")}${more ? CV.esc(more[0]) : ""}</span>`; f.style.display = "flex"; });

  // ---------- grid: column widths, row heights, gutters sized by the lines they carry ----------
  Object.values(els).forEach((e) => { e.w = e.el.offsetWidth; e.h = e.el.offsetHeight; });
  cols = [...new Set(drawn.map((id) => colOf[id]))].sort((a, b) => a - b);
  rows = [...new Set(drawn.map((id) => rowOf[id]))].sort((a, b) => a - b);
  colW = {}; gut = {}; rowH = {}; gap = {};
  drawn.forEach((id) => { colW[colOf[id]] = Math.max(colW[colOf[id]] || 0, els[id].w); rowH[rowOf[id]] = Math.max(rowH[rowOf[id]] || 0, els[id].h); });
  lines.forEach((L) => { const c = colOf[L.a]; gut[c] = (gut[c] || 0) + 1; gap[rowOf[L.b]] = (gap[rowOf[L.b]] || 0) + 1; });
  const passN = {}; lines.forEach((L) => { if (L.pass) { const c = colOf[L.a]; L.pi = passN[c] = (passN[c] || 0) + 1; gut[c] += 1; } }); // a pass-by line: an outer track of its own
  // a line into a card from a column to its right leaves its list on the left and runs down the gutter left of its own column
  lines.forEach((L) => { L.toLeft = colOf[L.b] < colOf[L.a]; });
  gutL = {}; lines.forEach((L) => { if (L.toLeft) { gutL[colOf[L.a]] = (gutL[colOf[L.a]] || 0) + 1; gut[colOf[L.a]]--; } });
  colX = {}; let x = 0;
  cols.forEach((c) => { x += gutL[c] ? 12 + TRACK * gutL[c] : 0; colX[c] = x; x += colW[c] + GUT0 + TRACK * (gut[c] || 0) + 20; });
  // y: each column stacks its cards in row order with one gap between them; a card a line enters sits below that line's source
  colBottom = {}; into = {}; lines.forEach((L) => (into[L.b] = into[L.b] || []).push(L));
  // a card off the spine is placed after the card whose step it hangs off (a branch of dearer cards hangs below its step, never above it,
  // so a column holds no empty run between a branch drawn at the top and the step it comes from)
  eff = {}; drawn.forEach((id) => (eff[id] = rowOf[id]));
  for (let k = 0, moved = true; moved && k < 60; k++) { moved = false; drawn.forEach((id) => { const ps = psOf(id); if (colOf[id] && ps && eff[ps] != null && eff[id] <= eff[ps]) { eff[id] = eff[ps] + 1; moved = true; } });
    lines.forEach((L) => { if (eff[L.b] <= eff[L.a]) { eff[L.b] = eff[L.a] + 1; moved = true; } }); // a line's card is placed after its source: every line runs down
    if (STAGES) cols.forEach((c) => { const L0 = drawn.filter((x) => colOf[x] === c).sort((a, b) => rowOf[a] - rowOf[b]); // a column keeps the model's row order
      for (let i = 1; i < L0.length; i++) if (eff[L0[i]] < eff[L0[i - 1]]) { eff[L0[i]] = eff[L0[i - 1]]; moved = true; } }); }
  drawn.slice().sort((a, b) => eff[a] - eff[b] || rowOf[a] - rowOf[b] || colOf[a] - colOf[b]).forEach((id) => {
    const c = colOf[id], n = (into[id] || []).length;
    let y0 = colBottom[c] != null ? colBottom[c] + ROWGAP0 + n * TRACK : 0;
    (into[id] || []).forEach((L) => { const A = els[L.a]; if (A.placed) y0 = Math.max(y0, A.y + A.h + ROWGAP0 + n * TRACK); });
    const ps = H.parent && H.parent[id] ? (B.steps.find((x) => x.id === H.parent[id]) || {}).on : null; // a branch starts below the step it hangs off
    if (ps && els[ps] && els[ps].placed && colOf[ps] !== c) y0 = Math.max(y0, els[ps].y + els[ps].h + ROWGAP0);
    const e = els[id]; e.x = colX[c]; e.y = y0; e.placed = true; e.run = colBottom[c] != null ? y0 - colBottom[c] : 0; colBottom[c] = y0 + e.h;
  });
  };
  arrange();
  // a branch card that would sit under a long empty run of its column (its source is far down another column) moves to the column, right
  // of the spine, where it leaves the shortest run, when that saves more than half a screen; a card a line enters from its own column
  // (a single next straight below its step) never moves. Then the board is arranged again.
  for (let pass = 0, movedAny = true; movedAny && pass < 4; pass++) { movedAny = false;
    drawn.slice().sort((a, b) => els[a].y - els[b].y).forEach((id) => { const e = els[id], c = colOf[id];
      if (!c || e.run <= 900 || (into[id] || []).some((L) => colOf[L.a] === c)) return;
      const grp = [id]; for (let i = 0; i < grp.length; i++) lines.forEach((L) => { if (L.a === grp[i] && colOf[L.b] === c && !grp.includes(L.b)) grp.push(L.b); }); // it moves with the cards it leads straight down to
      const yEnd = Math.max(...grp.map((x) => els[x].y + els[x].h)) + ROWGAP0;
      const bottomAbove = (k) => Math.max(-Infinity, ...drawn.filter((x) => !grp.includes(x) && colOf[x] === k && els[x].y < e.y).map((x) => els[x].y + els[x].h));
      const below = (k) => drawn.some((x) => !grp.includes(x) && colOf[x] === k && els[x].y + els[x].h > e.y && els[x].y < yEnd);
      let best = c, bestRun = e.run;
      (STAGES ? [...cols.filter((k) => k !== 0), Math.min(...cols) - 1, Math.max(...cols) + 1] : [...cols.filter((k) => k > 0), Math.max(...cols) + 1, c + 0.5, ...(c - 0.5 > 0 ? [c - 0.5] : [])]).forEach((k) => { /* a stage board: any column but the spine's, or a new outer one (G1 checks the width) */ /* a half number: a new column between two */ if (k === c || below(k) || (!cols.includes(k) && Object.values(colW).reduce((a, b) => a + b, 0) + Math.max(...grp.map((x) => els[x].w)) + 60 * (cols.length + 1) > 4100) /* G1 (agent 19): a new column only while the board stays within 3 screens */ || lines.some((L) => grp.includes(L.a) !== grp.includes(L.b) && Math.abs(k - colOf[grp.includes(L.a) ? L.b : L.a]) > 1)) return; /* its lines stay one column aside */ const b0 = bottomAbove(k), run = b0 === -Infinity ? 0 : e.y - b0;
        if (run >= 0 && run < bestRun - 450) { best = k; bestRun = run; } });
      if (best !== c) { grp.forEach((x) => (colOf[x] = best)); movedAny = true; } });
    if (movedAny) arrange(); }
  // no line ends above where it starts: such a destination stays a number jump ("→ N") without a line
  // a card over a long empty run of its column whose own lines allow it sinks to just above the card under it (a stage reached by
  // number only, drawn at the top of its column, waits there by its next card instead of leaving a screen of nothing)
  /* (2026-11-28, G8) a flat board too */ cols.forEach((c) => { const L0 = drawn.filter((x) => colOf[x] === c).sort((a, b) => els[a].y - els[b].y);
    for (let i = L0.length - 2; i >= 0; i--) { const X = els[L0[i]], Y = els[L0[i + 1]], W = i > 0 ? els[L0[i - 1]] : null;
      const ny = Y.y - ROWGAP0 - X.h; if (ny - (X.y + X.h) < 0 || Y.y - (X.y + X.h) <= 900 || (W && ny - (W.y + W.h) > 900)) continue;
      if (lines.some((L) => (L.a === X.id && els[L.b].y < ny + X.h + ROWGAP0) || (L.b !== X.id && L.a !== X.id && colOf[L.a] === c && colOf[L.b] === c && els[L.a].y < ny + X.h && els[L.b].y > ny))) continue;
      X.y = ny; } });
  const dropped = [], longSpine = [];
  for (let i = lines.length - 1; i >= 0; i--) { const A = els[lines[i].a], Bc = els[lines[i].b]; if (Bc.y < A.y + A.h) dropped.push(lines.splice(i, 1)[0]); }
  const spineX = els[startId].x + els[startId].w / 2;
  els.G.x = spineX - els.G.w / 2; els.G.y = -els.G.h - 40;
  if (els.S) { const top = Math.max(els.G.h, els.S.h); els.G.y = -top - 40; els.S.x = els.G.x + els.G.w + 40; els.S.y = -top - 40; } // the summary card: beside the goal, tops aligned
  Object.values(els).forEach((e) => { e.el.style.left = e.x + "px"; e.el.style.top = e.y + "px"; });

  // routes: from the row's right end, along the right edge of the step's own list (the first row on the outermost track, so no two
  // lines of one list cross), down into the gap above the target row, along it, and into the card from above: at its left part when
  // the line comes from its left, else at its right part. The caption starts after the left entries, "← N" ends before the right ones.
  const gapUsed = {};
  lines.forEach((L) => { const A = els[L.a], list = A.el.querySelector(".olist"); L.vx = L.pass ? colX[colOf[L.a]] + colW[colOf[L.a]] + 8 + TRACK * (Math.max(-1, ...lines.filter((M) => !M.pass && colOf[M.a] === colOf[L.a] && !M.toLeft).map((M) => M.track)) + L.pi) : L.toLeft ? A.x + list.offsetLeft - 18 - TRACK * L.track : (colOf[L.b] === colOf[L.a] ? A.x + list.offsetLeft + list.offsetWidth : colX[colOf[L.a]] + colW[colOf[L.a]]) + 8 + TRACK * L.track; }); // into another column: down the column's own right gutter
  function route(L) {
    const A = els[L.a], Bx = els[L.b];
    const row = A.el.querySelector(`.orow[data-o="${L.oi}"] .ot`), list = A.el.querySelector(".olist");
    const rr = row.getBoundingClientRect(), ar = A.el.getBoundingClientRect(); // measured before any zoom is applied (scale 1)
    const py = A.y + (rr.top - ar.top) + rr.height / 2;
    const px = L.toLeft ? A.x + list.offsetLeft - 2 : A.x + list.offsetLeft + list.offsetWidth + 2;
    const ri = (gapUsed[L.b] = (gapUsed[L.b] || 0) + 1);
    const ty = Bx.y - 6 - TRACK * ri;
    const cb = Bx.el.querySelector(".cardbox"), cl = Bx.x + cb.offsetLeft, cr = cl + cb.offsetWidth;
    let tx = L.left ? cl + 14 + 10 * (L.bi - 1) : cr - 14 - 10 * (L.bi - 1);
    if (L.sx != null) tx = L.vx; // the card is right below: the line goes straight down (its place in the head is kept free)
    if (tx === L.vx) return [[px, py], [L.vx, py], [L.vx, Bx.y + cb.offsetTop]];
    return [[px, py], [L.vx, py], [L.vx, ty], [tx, ty], [tx, Bx.y + cb.offsetTop]];
  }
  lines.forEach((L) => (L.pts = route(L)));
  // a stage board draws long lines only for the main way and the sure moves: any other move longer than one screen is a number jump
  const plen = (pts) => pts.slice(1).reduce((a, p, i) => a + Math.abs(p[0] - pts[i][0]) + Math.abs(p[1] - pts[i][1]), 0);
  if (STAGES) for (let i = lines.length - 1; i >= 0; i--) { const L = lines[i], s = B.steps.find((x) => x.id === H.parent[L.b]);
    const sure = s && s.on === L.a && [...new Set(OUT(s).filter((o) => o.class !== "again").map((o) => o.to))].join() === L.b;
    if (plen(L.pts) > 1440 && !(spine.includes(L.a) && spine[spine.indexOf(L.a) + 1] === L.b) && !sure) dropped.push(lines.splice(i, 1)[0]); }
  // a flat board too (agent 19, G2): a move longer than one screen that is not the main way's next card is a number jump, not a line
  if (!STAGES) for (let i = lines.length - 1; i >= 0; i--) { const L = lines[i];
    if (plen(L.pts) > 1440) { if (spine.includes(L.a) && spine[spine.indexOf(L.a) + 1] === L.b) longSpine.push({ a: L.a, b: L.b, len: plen(L.pts) }); dropped.push(lines.splice(i, 1)[0]); } }
  // (2026-11-28, G2) the main way's next card too: a line longer than one screen is its number ("→ N"), listed in longSpine
  const pathOf = (pts) => { const R = 8; let d0 = `M${pts[0]}`;
    for (let i = 1; i < pts.length - 1; i++) { const [px, py] = pts[i - 1], [cx, cy] = pts[i], [nx, ny] = pts[i + 1]; const l1 = Math.hypot(cx - px, cy - py), l2 = Math.hypot(nx - cx, ny - cy), r = Math.min(R, l1 / 2, l2 / 2);
      if (r < 0.5) { d0 += ` L${cx},${cy}`; continue; } d0 += ` L${cx - ((cx - px) / l1) * r},${cy - ((cy - py) / l1) * r} Q${cx},${cy} ${cx + ((nx - cx) / l2) * r},${cy + ((ny - cy) / l2) * r}`; }
    return d0 + ` L${pts[pts.length - 1]}`; };
  function draw() {
    svg.innerHTML = `<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--lineink)"/></marker></defs>` +
      lines.map((L) => `<path d="${pathOf(L.pts)}" class="ln${spine.includes(L.a) && spine.includes(L.b) ? " spine" : ""}" marker-end="url(#ah)"/>`).join("");
    drawMini();
  }

  // ---------- pointing and clicking ----------
  world.addEventListener("mouseover", (e) => { const r = e.target.closest("[data-go]"); if (r && els[r.dataset.go]) els[r.dataset.go].el.classList.add("hl"); });
  world.addEventListener("mouseout", (e) => { const r = e.target.closest("[data-go]"); if (r && els[r.dataset.go]) els[r.dataset.go].el.classList.remove("hl"); });
  const view = { x: 0, y: 0, k: 1 };
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v);
  function apply() {
    world.style.transform = `translate(${view.x}px,${view.y}px) scale(${view.k})`;
    let gg = 22 * view.k; while (gg < 12) gg *= 2;
    board.style.backgroundSize = `${gg}px ${gg}px`; board.style.backgroundPosition = `${view.x}px ${view.y}px`;
    drawMini();
  }
  let anim = 0;
  function centreOn(id) {
    const E = els[id]; if (!E) return;
    const k1 = view.k < 0.6 ? 1 : view.k, x1 = board.clientWidth / 2 - (E.x + E.w / 2) * k1, y1 = board.clientHeight / 3 - E.y * k1;
    const x0 = view.x, y0 = view.y, k0 = view.k, t0 = performance.now(), T = 450, me = ++anim;
    const step = (t) => { if (me !== anim) return; const u = Math.min(1, (t - t0) / T), e = u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2;
      view.x = x0 + (x1 - x0) * e; view.y = y0 + (y1 - y0) * e; view.k = k0 + (k1 - k0) * e; apply();
      if (u < 1) requestAnimationFrame(step); else { E.el.classList.add("flash"); setTimeout(() => E.el.classList.remove("flash"), 1000); } };
    requestAnimationFrame(step);
  }
  function bounds() { const L = Object.values(els); const x0 = Math.min(...L.map((e) => e.x)), y0 = Math.min(...L.map((e) => e.y)), x1 = Math.max(...L.map((e) => e.x + e.w), ...lines.flatMap((l) => l.pts.map((p) => p[0]))), y1 = Math.max(...L.map((e) => e.y + e.h));
    return { x: x0 - 30, y: y0 - 30, w: x1 - x0 + 60, h: y1 - y0 + 60 }; }
  function fit() { const r = bounds(), bw = board.clientWidth, bh = board.clientHeight; view.k = Math.min(1, bh / r.h, bw / r.w); view.x = bw / 2 - (r.x + r.w / 2) * view.k; view.y = (bh - r.h * view.k) / 2 - r.y * view.k; apply(); }
  function first() { view.k = 1; view.x = board.clientWidth / 2 - spineX; view.y = 12 - els.G.y; apply(); }
  // the step window: the same rows with the uses per craft (numbers only)
  function stageWindow(id) { // every rule of the stage, the small print included, with its share, uses and cost per craft
    const it = items[id]; let h = `<h2 class="wt">${CV.esc(voc("stage.card"))} ${numOf[id]}</h2><div class="wn">${CV.esc(it.totals_words || "")}</div><div class="wcard">${card(itemOf(id))}</div><div class="wnote">${CV.esc(it.summary || "")}</div>`;
    h += `<table class="t wtab">` + (stepsOn[id] || []).map((s) => `<tr><td class="num">${s.rule}.</td><td>${CV.esc(s.rule_words)} → ${CV.esc(s.title || stepName(s.action || {}))}</td><td class="num">${pc(s.share)}</td><td class="num">×${sig(s.uses_per_craft)}</td><td class="num">${money(s.cost_per_craft)}</td></tr>`).join("") + `</table>`;
    (stepsOn[id] || []).filter((s) => s.small_print).forEach((s) => { h += stepWindow(s.id).replace(/<div class="wcard">[\s\S]*?<\/div>(?=<)/, ""); });
    return h;
  }
  function rowsTable(rs) { return `<table class="t wtab">` + rs.map((o) => `<tr><td>${GLYPH[o.glyph || o.class] || ""}</td><td class="num">${pc(o.chance)}</td><td>${CV.esc(words(o))}</td><td>${CV.esc(o.mark || "")}</td></tr>`).join("") + `</table>`; }
  function foldTable(f) { return f && (f.rows || []).length ? `<div class="wnote"><b>${CV.esc(voc("stage.other_moves"))}</b></div><table class="t wtab">` + f.rows.map((r) => `<tr><td class="num">${pc(r.chance)}</td><td>${CV.esc(r.words || "")}</td><td>${CV.esc(r.exit_words || "")}</td></tr>`).join("") + `</table>` : ""; }
  function rareWindow() { // rule D: every rare stage with every rule, complete (the rows that go to one open this list)
    let h = `<h2 class="wt">${CV.esc(voc("stage.rare_button").replace("{n}", (B.stages_folded || []).length))}</h2>`;
    (B.stages_folded || []).forEach((it) => {
      h += `<h3 class="wt" id="rare-${CV.esc(it.id)}">${CV.esc(voc("stage.rare_stage").replace("{n}", it.n))} · ${CV.esc(it.totals_words || "")}</h3><div class="wcard">${card(it)}</div>` + (it.fold_words ? `<div class="wnote">${CV.esc(it.fold_words)}</div>` : "") + `<div class="wnote">${CV.esc(it.summary || "")}</div>`;
      (it.rule_steps || []).forEach((s) => { h += `<div class="wnote"><b>${s.rule}. ${CV.esc(s.rule_words)} → ${CV.esc(s.title || stepName(s.action || {}))}</b> · ${money(priceOf(s.action || {}))} · ${pc(s.share)}</div>` + rowsTable(OUT(s).slice().sort((x, y) => ord(x) - ord(y) || y.chance - x.chance)) + foldTable(s.folded); });
    });
    return h;
  }
  function summaryWindow() { // every row of the summary card, dearest first, with its totals
    const S = B.summary, cols = V.summary ? V.summary.cols : [];
    return `<h2 class="wt">${CV.esc(voc("summary.window"))}</h2><div class="wn"><b>${cents(S.mean)}</b> · ${sig(S.actions)} ${CV.esc(voc("summary.actions"))}</div><table class="t wtab"><tr>${cols.map((c) => `<th>${CV.esc(c)}</th>`).join("")}</tr>` +
      S.rows.map((r) => `<tr><td class="num">${r.n != null ? `<a href="#" data-go="${CV.esc((B.steps.find((s) => s.id === r.step) || {}).on || "")}">${r.n}</a>` : r.folded ? "…" : CV.esc(voc("summary.buy"))}</td><td>${CV.esc(r.title)}</td><td class="num">×${sig(r.uses)}</td><td class="num">${money(r.cost)}</td></tr>`).join("") + `</table>`;
  }
  function stepWindow(sid) {
    if (sid === "rare") return rareWindow();
    if (sid === "summary") return summaryWindow();
    if (sid === "goal") return `<h2 class="wt">${CV.esc(voc("summary.asks"))}</h2>` + (B.target.groups || []).map((g) => `<div class="wn">${CV.esc(g.heading || "")}</div><table class="t wtab">` + (g.rows || []).map((r) => `<tr><td>${CV.esc(r.text)}</td></tr>`).join("") + `</table>`).join(""); // the "one of" lists, off the card face
    if (sid === "buy" && STAGES) return `<h2 class="wt">${CV.esc(B.buy.title)}</h2><div class="wn">${money(B.buy.price)}</div>` + rowsTable(B.buy.outcomes || []) + foldTable(B.buy.folded);
    if (String(sid).startsWith("stage:")) return stageWindow(sid.slice(6));
    const st = B.steps.find((s) => s.id === sid); if (!st) return "";
    const a = st.action || {};
    const uses = st.uses_per_craft != null ? st.uses_per_craft : a.uses_per_craft, cost = st.cost_per_craft != null ? st.cost_per_craft : (priceOf(a) || 0) * (uses || 0);
    let h = `<h2 class="wt">${CV.esc(STAGES ? st.rule + ". " + st.rule_words + " → " + (st.title || stepName(a)) : st.title || stepName(a))}</h2><div class="wn">${money(priceOf(a))} · ×${sig(uses)} · <b>${money(cost)}</b></div><div class="wcard">${st.on ? card(itemOf(st.on)) : ""}</div>` + (st.notes || []).map((t) => `<div class="wnote">${CV.esc(t)}</div>`).join("");
    h += `<table class="t wtab">${OUT(st).slice().sort((x, y) => (STAGES ? ord(x) - ord(y) : 0) || y.chance - x.chance).map((o) => `<tr><td>${GLYPH[o.glyph || o.class] || ""}</td><td class="num">${pc(o.chance)}</td><td>${CV.esc(words(o))}</td><td>${STAGES && o.rare ? CV.esc(o.mark || "") : o.class !== "again" && isItem(o.to) && isDrawn.has(o.to) ? `<a href="#" data-go="${o.to}">${label(o.to)}</a>` : o.to === "goal" ? "✓" : ""}</td></tr>`).join("")}</table>`;
    OUT(st).filter((o) => o.alt_list).forEach((o) => { // a row cut to "или ещё N": its whole list
      h += `<div class="wnote"><b>${CV.esc(voc("fold.alt_head").replace("{p}", pc(o.chance)))}</b></div><table class="t wtab">` + o.alt_list.map((a) => `<tr><td class="num">${pc(a.chance)}</td><td>${CV.esc(a.words)}</td></tr>`).join("") + `</table>`;
    });
    const fr = (st.folded && st.folded.rows) || [];
    if (fr.length) { // every folded outcome of this step: chance, what happened, the next action, where it comes back to the board
      const cols = V.fold && V.fold.window_cols ? V.fold.window_cols : [];
      h += `<div class="wnote"><b>${CV.esc(voc("fold.window_head"))}</b></div><table class="t wtab wfold"><tr>${cols.map((c) => `<th>${CV.esc(c)}</th>`).join("")}</tr>` +
        fr.map((r) => `<tr class="frow"><td class="num">${pc(r.chance)}</td><td>${CV.esc(r.words || "")}</td><td>${CV.esc(r.then_words || "")}</td><td>${CV.esc(r.exit_words || "")}</td></tr>`).join("") + `</table>`;
    }
    return h;
  }
  document.addEventListener("click", (e) => { const gl = e.target.closest(".modal [data-go]"); if (!gl) return; e.preventDefault(); const mo = document.getElementById("cv-modal"); if (mo) mo.classList.remove("on"); centreOn(gl.dataset.go); });
  CV.board({ board, view, apply, ignore: "#mini, #mini-btn",
    grab: () => null,
    click: (t) => { const g = t.closest("[data-go]"); if (g) return centreOn(g.dataset.go); const op = t.closest("[data-open]"); if (op) return CV.modal(stepWindow(op.dataset.open));
      const p = t.closest(".pill[data-step]"); if (p) return CV.modal(stepWindow(p.dataset.step)); } });
  const mini = document.getElementById("mini");
  function drawMini() {
    if (!mini || !mini.classList.contains("on")) { if (mini) mini.style.display = "none"; return; }
    mini.style.display = "block";
    const ctx = mini.getContext("2d"), r = bounds(), s = Math.min(mini.width / r.w, mini.height / r.h), ox = (mini.width - r.w * s) / 2;
    ctx.clearRect(0, 0, mini.width, mini.height); ctx.fillStyle = css("--panel"); ctx.fillRect(0, 0, mini.width, mini.height);
    Object.values(els).forEach((e) => { ctx.fillStyle = e.id === "G" ? css("--amber") : "#444"; ctx.fillRect(ox + (e.x - r.x) * s, (e.y - r.y) * s, Math.max(2, e.w * s), Math.max(2, e.h * s)); });
    ctx.strokeStyle = css("--ink"); ctx.strokeRect(ox + (-view.x / view.k - r.x) * s, (-view.y / view.k - r.y) * s, (board.clientWidth / view.k) * s, (board.clientHeight / view.k) * s);
    mini._m = { r, s, ox };
  }
  CV.minimap(mini, (X, Y) => { const { r, s, ox } = mini._m, rc = mini.getBoundingClientRect(); view.x = board.clientWidth / 2 - ((X - rc.left - ox) / s + r.x) * view.k; view.y = board.clientHeight / 2 - ((Y - rc.top) / s + r.y) * view.k; apply(); });
  document.getElementById("d-fit").onclick = fit;
  const dr = document.getElementById("d-rare"); if (dr) dr.onclick = () => CV.modal(rareWindow());
  const mb = document.getElementById("mini-btn");
  mb.onclick = () => { mini.classList.toggle("on"); mb.classList.toggle("on", mini.classList.contains("on")); drawMini(); };
  draw();
  if (/fit/.test(location.search)) fit(); else first();
  addEventListener("resize", apply);
  const r0 = bounds();
  // what the gates read (render/tools/gates.py)
  window.__cb = { apply, view, els, fit, centreOn, stepWindow, spine, parent: H.parent || {}, width: r0.w, height: r0.h, lines: lines.map((L) => ({ a: L.a, b: L.b, oi: L.oi, pts: L.pts, main: !!(L.o && L.o.main) })), rowOf, colOf, numOf, drawn, eff, dropped: dropped.map((L) => ({ a: L.a, b: L.b })), longSpine,
    missing: [...missing], model: { kind: B.kind, steps: B.steps.map((s) => ({ id: s.id, on: s.on, op: STAGES ? s.rule + ":" : "", drawn: isDrawn.has(s.on) && !s.small_print, outcomes: OUT(s).map((o) => ({ chance: o.chance, to: o.to, words: words(o), cls: o.class, rare: !!o.rare, mark: o.mark || "" })), folded: s.folded || null })) } };
  };
  const fonts = document.fonts ? Promise.all(['14.3px "Fontin SmallCaps"', '19px "Fontin SmallCaps"', '13px "Fontin SmallCaps"', '14.3px "CV Cyrillic Serif"'].map((f) => document.fonts.load(f))).catch(() => null) : Promise.resolve();
  fonts.then(go);
})();
