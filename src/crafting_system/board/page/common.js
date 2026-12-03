/* craftview common code: data access, words, mod lines, item cards, the main line, the step details window.
   DATA = {R11: {...}, R13: {...}} is put in front of this file by tools/build.py. */
"use strict";
const CV = {};
(function () {
  const CRAFTS = Object.keys(DATA);
  CV.crafts = CRAFTS;
  CV.craftId = function () {
    const h = (location.hash || "").replace("#", "").toUpperCase();
    return CRAFTS.includes(h) ? h : CRAFTS[0];
  };

  // ---------- numbers ----------
  const nf = (d) => new Intl.NumberFormat("ru-RU", { maximumFractionDigits: d, minimumFractionDigits: 0 });
  CV.num = function (x, d) {
    if (x == null || isNaN(x)) return "—";
    if (d == null) d = Math.abs(x) >= 100 ? 0 : Math.abs(x) >= 10 ? 1 : 2;
    return nf(d).format(x);
  };
  CV.chaos = (x) => (x == null ? "—" : (x === 0 ? "бесплатно" : "≈ " + CV.num(x) + " Chaos"));
  CV.pct = function (p) {
    if (p == null) return "—";
    const v = p * 100;
    if (v > 0 && v < 0.01) return "< 0,01%";
    if (v >= 99.95 && v < 100) return "> 99,9%";
    return new Intl.NumberFormat("ru-RU", { minimumFractionDigits: v >= 1 ? 1 : 2, maximumFractionDigits: v >= 1 ? 1 : 2 }).format(v) + "%"; // one rule with the dump: one decimal from 1%, two below
  };
  CV.esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // ---------- words: the planner's English prose to Russian, mod text stays as in the game ----------
  const NOTE_RU = {
    "reforges a rare item and keeps only the fractured mod: no Scouring first, the item stays rare":
      "перекатывает редкий предмет, остаётся только Fractured-мод; Orb of Scouring перед этим не нужен, предмет остаётся редким",
  };
  CV.note = function (t) {
    if (NOTE_RU[t]) return NOTE_RU[t];
    if (t.startsWith("each time an item comes back here the craft is gone"))
      return "крафт верстака снимается, когда предмет возвращается сюда с других шагов, поэтому его оплачивают снова; цена шага считает каждый раз";
    return t;
  };
  CV.tierWord = function (t) {
    if (!t) return "";
    return t.replace("tier too low", "тир ниже нужного").replace(/^any of (\d+) tiers$/, "любой из $1 тиров")
      .replace("or better", "или выше").replace(/^at least (\d+) of (\d+)$/, "≥ $1 из $2").replace(/^in some$/, "на части предметов")
      .replace(/^(\w+) essence$/, "только $1 Essence");
  };
  CV.cond = function (t) {
    if (!t) return "";
    let s = " " + t + " ";
    s = s.replace(/^ the target /, " цель достигнута ");
    s = s.replace(/^ not yet, this step again /, " ещё не вышло: этот шаг снова ");
    s = s.replace(/^ the start item bought again /, " куплен новый исходный предмет ");
    s = s.replace(/ one of these lost: /g, " потерян один из: ");
    s = s.replace(/^ removed: /, " сняты: ");
    s = s.replace(/ · crafted removed,/g, " · crafted — снят,");
    s = s.replace(/ lost,/g, " — потерян,");
    s = s.replace(/(^ |, |; )or with /g, "$1или есть: ").replace(/(^ |, |; )with /g, "$1есть: ");
    s = s.replace(/(^ |, |; )or without /g, "$1или нет: ").replace(/(^ |, |; )without /g, "$1нет: ");
    s = s.replace(/, not yet, this step again /, "; ещё не вышло: этот шаг снова ");
    s = s.replace(/, this step again /, "; этот шаг снова ");
    s = s.replace(/(^ |, )then (.+?) $/, "$1дальше: $2 ");
    s = s.replace(/an unwanted prefix/g, "ненужный префикс").replace(/an unwanted suffix/g, "ненужный суффикс");
    s = s.replace(/(\d+) unwanted prefixes/g, "ненужных префиксов: $1").replace(/(\d+) unwanted suffixes/g, "ненужных суффиксов: $1");
    s = s.replace(/at most (\d+) unwanted prefix/g, "не больше $1 ненужного префикса");
    s = s.replace(/at least (\d+) open prefix(es)?/g, "свободных префиксов ≥ $1").replace(/at least (\d+) open suffix(es)?/g, "свободных суффиксов ≥ $1");
    s = s.replace(/(\d+) open prefix(es)?/g, "свободных префиксов: $1").replace(/(\d+) open suffix(es)?/g, "свободных суффиксов: $1");
    s = s.replace(/no open prefix/g, "нет свободного префикса").replace(/no open suffix/g, "нет свободного суффикса");
    s = s.replace(/ · tier too low/g, " · тир ниже нужного").replace(/ · (\w+) essence/g, " · только $1 Essence");
    s = s.replace(/ · or better/g, " или выше").replace(/(T\d+) or better/g, "$1 или выше");
    s = s.replace(/crafted mods removed/g, "крафты верстака сняты").replace(/a rare item/g, "редкий предмет");
    return s.trim();
  };
  CV.tierLine = function (t) {
    return t.replace(/\(target\)/g, "(нужно)").replace(/ each/g, " каждый").replace(/none ≈/g, "мод не выпал ≈")
      .replace(/(T\d+) to (T\d+)/g, "$1–$2").replace(/(T\d+) and (T\d+)/g, "$1 и $2");
  };
  CV.accept = function (t) {
    return t.replace(/^item level (\d+) or more$/, "Item Level ≥ $1").replace(/^no influence$/, "без влияний")
      .replace(/^not corrupted$/, "не Corrupted").replace(/^other mods: any$/, "остальные моды: любые")
      .replace(/^(.+) mods$/, (m, a) => "модов на предмете: " + a.replace(/ or /g, " или "))
      .replace(/^fractured: /, "Fractured: ");
  };
  CV.goalLine = function (t) { return CV.cond(t).replace(/ · crafted/g, " · крафт верстака").replace(/ · fractured/g, " · Fractured"); };
  const KIND_RU = { buy: "купить", restart: "купить заново", check: "проверить купленный", bench: "верстак", beast: "зверь (Bestiary)", essence: "эссенция", currency: "сфера" };
  CV.kindWord = (k) => KIND_RU[k] || k;
  CV.stepTitle = function (st) {
    let t = st.title;
    if (st.kind === "check") return "Проверь моды купленного предмета";
    if (st.kind === "restart") return t.replace(/^Restart: buy (.+) again$/, "Купи заново: $1");
    if (st.kind === "buy") return t.replace(/^Buy /, "Купи: ");
    if (st.kind === "bench") return t.replace(/^Benchcraft: /, "Верстак: ");
    return t;
  };

  // ---------- mods and item cards ----------
  const ANY = { "any mod": "любой мод", "any mod or empty": "любой мод или пусто", "empty": "пусто" };
  CV.modKey = (m) => m.side + "|" + m.text + "|" + (m.tier || "") + "|" + m.marks.join(",");
  CV.modHtml = function (m, cls) {
    const any = ANY[m.text];
    if (any) return `<div class="mod any ${cls || ""}"><span class="t">${any}</span></div>`;
    let tier = m.tier ? `<span class="tier${/too low/.test(m.tier) ? " low" : ""}">${CV.esc(CV.tierWord(m.tier))}</span>` : "";
    const marks = m.marks.filter((k) => k !== "influence").map((k) => `<span class="mk ${k}">${k === "crafted" ? "Crafted" : k === "fractured" ? "Fractured" : CV.esc(k)}</span>`).join("");
    const noval = /#/.test(m.text) ? `<span class="nodata" title="план не даёт значений этого тира">значения?</span>` : "";
    return `<div class="mod ${m.tone === "wanted" ? "wanted" : ""} ${cls || ""}"><span class="t">${CV.esc(m.text)}</span>${noval}${marks}${tier}</div>`;
  };
  // card: item card; prev: an earlier card to mark what is new (green) and what went away (struck)
  CV.cardHtml = function (c, opts) {
    opts = opts || {};
    if (!c) return `<div class="item"><span class="nodata">нет карточки предмета</span></div>`;
    const prev = opts.prev;
    const keys = (side) => new Set((prev ? prev[side] : []).filter((m) => !ANY[m.text]).map(CV.modKey));
    const side = (name, ru) => {
      const list = c[name];
      if (!list.length) return "";
      const before = keys(name);
      const now = new Set(list.map(CV.modKey));
      let h = `<div class="sideh">${ru}</div>`;
      h += list.map((m) => CV.modHtml(m, prev && !ANY[m.text] && !before.has(CV.modKey(m)) ? "new" : "")).join("");
      if (prev) prev[name].filter((m) => !ANY[m.text] && !now.has(CV.modKey(m))).forEach((m) => (h += CV.modHtml(m, "gone")));
      return h;
    };
    let props = [c.rarity].concat(c.properties.map((p) => p.replace(/^item level (\d+)$/, "Item Level $1"))).join(" · ");
    let h = `<div class="item">`;
    if (!opts.noname) h += `<div class="iname">${CV.esc(c.base)}</div><div class="iprops">${CV.esc(props)}</div>`;
    h += side("implicits", "Implicit") + side("prefixes", "Префиксы") + side("suffixes", "Суффиксы");
    if (c.offer && c.offer.length) h += `<div class="sideh">Скрытый мод может стать</div>` + c.offer.map((m) => CV.modHtml(m)).join("");
    (c.maybe || []).forEach((g) => {
      let head = g.heading.replace(/^at least (\d+) of (\d+) of these:$/, "нужно минимум $1 из $2:");
      const isSome = /^only on some/.test(g.heading);
      if (isSome) {
        const n = g.mods.length;
        h += `<details class="maybe"><summary>«любой мод» здесь бывает одним из ${n} нужных модов (у части предметов)</summary>${g.mods.map((m) => CV.modHtml(m)).join("")}</details>`;
      } else {
        h += `<div class="maybe"><div class="sideh">${CV.esc(head)} (займут свободные слоты)</div>${g.mods.map((m) => CV.modHtml(m)).join("")}</div>`;
      }
    });
    return h + `</div>`;
  };

  // ---------- the craft as a graph: traffic, main line, labels ----------
  CV.model = function (craft) {
    const d = DATA[craft];
    const byN = {};
    d.steps.forEach((s) => (byN[s.n] = s));
    const edges = [];
    d.steps.forEach((s) => s.outcomes.forEach((o, i) => {
      edges.push({ from: s.n, to: o.kind === "target" ? "T" : o.to, o, i, traffic: (s.uses_per_craft || 0) * o.chance });
    }));
    // main line: from the start, each time the next step most items go to (and from which the target can still be reached
    // without coming back to a step already on the line); it ends when the target itself is where most items go.
    const toT = (n, seen) => {
      const todo = [n], got = new Set([n]);
      while (todo.length) {
        const x = todo.pop();
        for (const e of edges) {
          if (e.from !== x) continue;
          if (e.to === "T") return true;
          if (!got.has(e.to) && !seen.has(e.to)) { got.add(e.to); todo.push(e.to); }
        }
      }
      return false;
    };
    const line = [d.start_step];
    const seen = new Set(line);
    for (let cur = d.start_step, guard = 0; guard < 100; guard++) {
      const next = {};
      edges.forEach((e) => { if (e.from === cur && e.to !== cur && (e.to === "T" || !seen.has(e.to))) next[e.to] = (next[e.to] || 0) + e.traffic; });
      const cands = Object.keys(next).map((k) => (k === "T" ? "T" : Number(k))).filter((k) => k === "T" || toT(k, seen)).sort((x, y) => next[y] - next[x]);
      if (!cands.length || cands[0] === "T") break;
      cur = cands[0];
      line.push(cur);
      seen.add(cur);
    }
    if (line[0] !== d.start_step) line.unshift(d.start_step);
    const side = d.steps.map((s) => s.n).filter((n) => !line.includes(n));
    const label = {};
    line.forEach((n, i) => (label[n] = i + 1));
    side.forEach((n, i) => (label[n] = line.length + i + 1));
    const pos = {};
    line.forEach((n, i) => (pos[n] = i));
    pos.T = line.length;
    return { d, byN, edges, line, side, label, pos };
  };
  // a short words for one outcome, seen from its step
  CV.outcomeWord = function (M, s, o) {
    const sure = !s.outcomes.some((x) => x.kind === "again") && s.kind === "bench";
    const p = CV.pct(o.chance);
    if (o.kind === "target") return { cls: "good", short: `готово ${p}`, long: `готовый предмет (${p} ${sure ? "предметов" : "за раз"})` };
    if (o.kind === "again") return { cls: "again", short: `не вышло ${p} — ещё раз`, long: `ещё не вышло (${p}): используй снова` };
    const to = M.label[o.to];
    if (o.to === s.n) return { cls: "bad", short: `не вышло ${p} — заново этот шаг`, long: `не вышло (${p}): нужное потеряно, этот шаг заново` };
    const onLine = M.pos[o.to] != null && M.pos[s.n] != null;
    if (onLine && M.pos[o.to] === M.pos[s.n] + 1 && o.kind !== "fail") return { cls: "good", short: `вышло ${p}`, long: `вышло (${p}): дальше шаг ${to}` };
    if (o.kind === "fail" || (onLine && M.pos[o.to] < M.pos[s.n]))
      return { cls: "bad", short: `не вышло ${p} → шаг ${to}`, long: `не вышло (${p}): вернись к шагу ${to}` };
    if (M.pos[o.to] == null) return { cls: "side", short: `иначе ${p} → шаг ${to}`, long: `иначе (${p}): боковой шаг ${to}` };
    return { cls: "good", short: `${p} → шаг ${to}`, long: `сразу к шагу ${to} (${p})` };
  };

  // ---------- the header: craft switch, proof line, totals ----------
  CV.proofHtml = function (d) {
    const p = d.summary.proof;
    const m = /in (\d+) batches and finished (\d+)/.exec(p.detail || "");
    const why = p.proved ? "дешевле способа нет среди методов, которые искал планировщик"
      : "дешевле способ может быть: поиск остановлен по времени или памяти" + (m ? ` (закончено ${m[2]} групп методов из ${m[1]})` : "");
    return `<div class="proof ${p.proved ? "yes" : "no"}"><b>${CV.esc(p.words)}</b> — ${why}</div>`;
  };
  CV.sumHtml = function (d) {
    const s = d.summary;
    const div = /\(([\d.]+) Divine\)/.exec(s.mean_text);
    const p90 = s.p90_chaos != null ? `<div class="k"><b>${CV.chaos(s.p90_chaos)}</b><span>9 крафтов из 10 обходятся не дороже</span></div>`
      : `<div class="k"><b>—</b><span>«9 из 10 не дороже» не посчитано (расчёт остановлен по времени)</span></div>`;
    const date = (s.prices_from || "").replace(/^league (\w+), fetched (.+)$/, "лига $1, цены от $2");
    return `<div class="sum"><div class="k"><b>${CV.chaos(s.mean_chaos)}</b><span>в среднем за крафт${div ? ` (≈ ${div[1].replace(".", ",")} Divine)` : ""}, с покупкой основы</span></div>${p90}
      <div class="k"><b>${d.steps.length}</b><span>шагов в плане</span></div><div class="k"><b class="small">${CV.esc(date)}</b><span>откуда цены</span></div></div>`;
  };
  CV.targetLine = function (d) {
    return d.title.replace(/^Route to craft: /, "Цель: ").replace(/, with /, ", с модами: ");
  };
  CV.topBar = function (vname, extra) {
    const cur = CV.craftId();
    const links = CV.crafts.map((c) => `<a href="#${c}" class="${c === cur ? "on" : ""}" onclick="setTimeout(()=>location.reload(),0)">${c}: ${CV.esc(DATA[c].target.base)}</a>`).join("");
    return `<div class="top"><a href="index.html" class="small">← все варианты</a><span class="vname">${vname}</span><span class="crafts">${links}</span><span class="sp"></span>${extra || ""}<button onclick="CV.theme()">светлая / тёмная</button></div>`;
  };
  CV.theme = function () {
    const r = document.documentElement;
    const dark = r.dataset.theme ? r.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    r.dataset.theme = dark ? "light" : "dark";
    try { localStorage.setItem("cv-theme", r.dataset.theme); } catch (e) {}
  };
  try { const t = localStorage.getItem("cv-theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) {}

  // ---------- one step in full (the window a click opens) ----------
  CV.priceHtml = function (st) {
    const pp = st.price_per_use;
    if (st.kind === "check") return "бесплатно: предмет уже оплачен при покупке";
    if (pp.items.length) return pp.items.map((i) => `${i.count} × ${CV.esc(i.name)}`).join(" + ") + ` = <b>${CV.chaos(pp.chaos)}</b>`;
    return `<b>${CV.chaos(pp.chaos)}</b>`;
  };
  CV.stepHtml = function (M, n) {
    const st = M.byN[n];
    const into = M.edges.filter((e) => e.to === n && e.from !== n).sort((a, b) => b.traffic - a.traffic);
    let h = `<h2 style="margin:0 0 4px">Шаг ${M.label[n]}. ${CV.esc(CV.stepTitle(st))}</h2>`;
    h += `<div class="muted small">${CV.kindWord(st.kind)}${M.pos[n] == null ? " · боковой шаг" : ""}${st.can_finish ? " · здесь крафт может закончиться" : ""}</div>`;
    h += `<table class="t" style="margin:8px 0"><tr><th>цена за раз</th><td>${CV.priceHtml(st)}</td></tr>`;
    if (st.kind !== "buy") h += `<tr><th>раз за крафт</th><td>в среднем ${CV.num(st.uses_per_craft)}${st.arrivals_per_craft ? ` (предмет приходит сюда ≈ ${CV.num(st.arrivals_per_craft)} раз)` : ""}</td></tr>`;
    h += `<tr><th>стоит за крафт</th><td><b>${CV.chaos(st.step_cost_chaos)}</b></td></tr>`;
    h += `<tr><th>шаг бывает</th><td>в ${CV.pct(st.reached_chance)} крафтов</td></tr></table>`;
    if (st.trade && st.trade.url) h += `<p><a href="${CV.esc(st.trade.url)}" target="_blank" rel="noopener">Поиск на трейд-сайте</a>${st.trade.not_in_link.length ? ` <span class="muted small">(в ссылке нет: ${CV.esc(st.trade.not_in_link.join(", ").replace("not in the link: ", ""))})</span>` : ""}</p>`;
    if (st.accepts.length) h += `<div class="small"><b>Подходит предмет:</b> ${st.accepts.map((a) => CV.esc(CV.accept(a))).join("; ")}</div>`;
    if (st.goal.length) h += `<div class="small"><b>Шаг ведёт к:</b> ${st.goal.map((a) => CV.esc(CV.goalLine(a))).join("; ")}</div>`;
    st.notes.forEach((t) => (h += `<div class="warnbox" style="margin:6px 0">${CV.esc(CV.note(t))}</div>`));
    if (into.length) {
      h += `<h3>Предмет приходит сюда</h3>`;
      into.forEach((e) => {
        h += `<details class="more"><summary>из шага ${M.label[e.from]} (${CV.esc(CV.stepTitle(M.byN[e.from]))}), ≈ ${CV.num(e.traffic)} раз за крафт</summary>${CV.cardHtml(e.o.item)}</details>`;
      });
    }
    h += `<h3>Что выходит за одно использование</h3><table class="t"><tr><th>исход</th><th class="num">шанс</th><th>предмет после</th></tr>`;
    st.outcomes.slice().sort((a, b) => b.chance - a.chance).forEach((o) => {
      const w = CV.outcomeWord(M, st, o);
      h += `<tr><td><span class="chip ${w.cls}">${CV.esc(w.long)}</span><div class="cond">${CV.esc(CV.cond(o.when))}</div></td><td class="num">${CV.pct(o.chance)}</td><td style="min-width:260px">${o.kind === "again" ? '<span class="muted small">предмет не изменился так, как нужно; тот же шаг</span>' : `<details class="more"><summary>карточка</summary>${CV.cardHtml(o.item)}</details>`}</td></tr>`;
    });
    h += `</table>`;
    if (st.tier_chances.length) h += `<h3>Шансы тиров за раз</h3><ul class="small">${st.tier_chances.map((t) => `<li>${CV.esc(CV.tierLine(t))}</li>`).join("")}</ul>`;
    return h;
  };
  CV.modal = function (html) {
    let bg = document.getElementById("cv-modal");
    if (!bg) {
      bg = document.createElement("div");
      bg.id = "cv-modal";
      bg.className = "modal-bg";
      bg.innerHTML = `<div class="modal"><button class="x" title="закрыть">×</button><div class="body"></div></div>`;
      bg.addEventListener("click", (e) => { if (e.target === bg || e.target.classList.contains("x")) bg.classList.remove("on"); });
      document.addEventListener("keydown", (e) => { if (e.key === "Escape") bg.classList.remove("on"); });
      document.body.appendChild(bg);
    }
    bg.querySelector(".body").innerHTML = html;
    bg.classList.add("on");
    if (CV.fitItems) CV.fitItems(bg);
  };
  CV.leavesHtml = function (d) {
    const SKIP = ["How the methods were searched", "Items drawn together", "What an item card shows", "Time and memory limits that stopped a stage"];
    const RU = {
      "Methods this run was not set to use": "Методы, выключенные в этом запуске",
      "Methods the planner cannot use yet": "Методы, которые планировщик пока не умеет",
      "Methods the planner cannot work out on this item": "Методы, которые планировщик не может просчитать на этом предмете",
      "Corrupting methods the target does not ask for": "Методы с Corrupt (цель их не просит)",
      "Memory Strands": "Memory Strands",
      "Bench crafts that count for nothing": "Крафты верстака без пользы",
      "Actions that add one fixed mod nobody wants": "Действия, добавляющие один ненужный мод",
      "Methods not searched to the end": "Методы, проверенные не до конца",
      "Percentiles": "Разброс цены",
    };
    const items = d.leaves_out.filter((f) => !SKIP.includes(f.label)).map((f) => `<li><b>${CV.esc(RU[f.label] || f.label)}</b>: <span class="small">${CV.esc(f.lines.map((l) => l.text).join(" "))}</span></li>`).join("");
    return `<details class="more"><summary>Что этот план не рассматривал (текст планировщика, англ.)</summary><ul class="leaves">${items}</ul></details>`;
  };
  CV.approxHtml = function (d) {
    const a = d.summary.approximate_inputs;
    if (!a.length) return "";
    return `<details class="more"><summary>Приблизительные данные, на которых стоит план (${a.length})</summary><ul class="small">${a.map((t) => `<li>${CV.esc(t)}</li>`).join("")}</ul></details>`;
  };
})();
/* the shopping list (variant C, and the side sheet of variant D) */
CV.shopHtml = function (M) {
  const d = M.d, shop = {};
  const add = (k, qty, chaos, n) => { shop[k] = shop[k] || { name: k, qty: 0, chaos: 0, steps: new Set() }; shop[k].qty += qty; shop[k].chaos += chaos; shop[k].steps.add(n); };
  d.steps.forEach((st) => {
    const uses = st.uses_per_craft || 0;
    st.price_per_use.items.forEach((it) => add(it.name, it.count * uses, uses * (st.price_per_use.items.length === 1 ? st.price_per_use.chaos : it.chaos_each_use), st.n));
    if ((st.kind === "buy" || st.kind === "restart") && st.price_per_use.chaos)
      add("основа: " + st.title.replace(/^Buy /, "").replace(/^Restart: buy (.+) again$/, "$1"), uses, uses * st.price_per_use.chaos, st.n);
  });
  const rows = Object.values(shop).sort((a, b) => b.chaos - a.chaos);
  const total = rows.reduce((a, r) => a + r.chaos, 0);
  let h = `<table class="t"><tr><th>что</th><th class="num">сколько</th><th class="num">Chaos</th></tr>`;
  rows.forEach((r) => (h += `<tr><td>${CV.esc(r.name)}</td><td class="num">${CV.num(r.qty)}</td><td class="num">${CV.num(r.chaos)}</td></tr>`));
  return h + `<tr><th>итого</th><th></th><th class="num">${CV.num(total)}</th></tr></table><p class="small muted">Средние за один крафт.</p>`;
};
/* the board's pointer: pan by dragging empty space, drag a card, click under 4 px of movement (never both), wheel zoom toward the
   cursor (pinch = ctrl+wheel zooms, a two-finger trackpad scroll pans). A drag ends on pointerup, pointercancel, lost capture, window
   blur, and any move with no button held, so it can never stick to the cursor. h: {board, view, apply, grab(target), click(target),
   ignore (selector), onAny()} */
CV.board = function (h) {
  const board = h.board;
  let drag = null;
  const end = (e, asClick) => {
    const dr = drag;
    drag = null;
    if (!dr) return;
    try { if (board.hasPointerCapture(dr.id)) board.releasePointerCapture(dr.id); } catch (x) {}
    board.classList.remove("dragging");
    if (dr.moved) { dr.suppress = true; suppressUntil = performance.now() + 300; return; }
    if (asClick) h.click(dr.target);
  };
  let suppressUntil = 0;
  board.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || (h.ignore && e.target.closest(h.ignore))) return;
    e.preventDefault();
    if (drag) end(null, false);
    const g = h.grab(e.target);
    drag = { id: e.pointerId, sx: e.clientX, sy: e.clientY, vx: h.view.x, vy: h.view.y, moved: false, target: e.target, g, gx: g ? g.x : 0, gy: g ? g.y : 0 };
    try { board.setPointerCapture(e.pointerId); } catch (x) {}
  });
  board.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (e.buttons === 0) return end(e, false);
    const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy;
    if (!drag.moved && Math.abs(dx) + Math.abs(dy) <= 4) return;
    if (!drag.moved) { drag.moved = true; board.classList.add("dragging"); if (h.onAny) h.onAny(); }
    if (drag.g) drag.g.set(drag.gx + dx / h.view.k, drag.gy + dy / h.view.k);
    else { h.view.x = drag.vx + dx; h.view.y = drag.vy + dy; h.apply(); }
  });
  board.addEventListener("pointerup", (e) => { if (drag && e.pointerId === drag.id) end(e, true); });
  board.addEventListener("pointercancel", () => end(null, false));
  board.addEventListener("lostpointercapture", () => end(null, false));
  window.addEventListener("blur", () => end(null, false));
  window.addEventListener("pointerup", () => end(null, false)); // released anywhere else: the drag stops, no click
  board.addEventListener("click", (e) => { if (performance.now() < suppressUntil) { e.preventDefault(); e.stopPropagation(); } }, true);
  board.addEventListener("dragstart", (e) => e.preventDefault());
  board.addEventListener("selectstart", (e) => { if (!e.target.closest || !e.target.closest(".modal")) e.preventDefault(); });
  board.addEventListener("wheel", (e) => {
    e.preventDefault();
    const trackpadPan = !e.ctrlKey && e.deltaMode === 0 && (e.deltaX !== 0 || (Math.abs(e.deltaY) < 40 && !Number.isInteger(e.deltaY)));
    if (trackpadPan) { h.view.x -= e.deltaX; h.view.y -= e.deltaY; h.apply(); if (h.onAny) h.onAny(); return; }
    const rect = board.getBoundingClientRect();
    const cx = e.clientX - rect.left, cy = e.clientY - rect.top;
    const k2 = Math.max(0.08, Math.min(2.5, h.view.k * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015))));
    h.view.x = cx - ((cx - h.view.x) * k2) / h.view.k; h.view.y = cy - ((cy - h.view.y) * k2) / h.view.k; h.view.k = k2;
    h.apply(); if (h.onAny) h.onAny();
  }, { passive: false });
  board.querySelectorAll("a, img").forEach((x) => (x.draggable = false));
};
/* the minimap: a click jumps there; press and drag keeps the view centred under the pointer (also outside the minimap) until release.
   Same end rules as the board: pointerup, pointercancel, lost capture, window blur, a move with no button held. */
CV.minimap = function (mini, moveTo) {
  let id = null;
  const end = () => { if (id == null) return; try { if (mini.hasPointerCapture(id)) mini.releasePointerCapture(id); } catch (x) {} id = null; };
  mini.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    id = e.pointerId;
    try { mini.setPointerCapture(id); } catch (x) {}
    moveTo(e.clientX, e.clientY);
  });
  mini.addEventListener("pointermove", (e) => {
    if (id == null || e.pointerId !== id) return;
    if (e.buttons === 0) return end();
    e.preventDefault();
    moveTo(e.clientX, e.clientY);
  });
  mini.addEventListener("pointerup", end);
  mini.addEventListener("pointercancel", end);
  mini.addEventListener("lostpointercapture", end);
  window.addEventListener("blur", end);
  window.addEventListener("pointerup", end);
  mini.addEventListener("dragstart", (e) => e.preventDefault());
};
