/* FaroINE · "Datos reales" showcase.
 * A WebGL2 lighthouse beam sweeps over SVG charts of real INE figures and points at
 * whatever the chart is drawing, or at what the reader hovers. The figures come from
 * the JSON block written by scripts/showcase_data.py. No libraries.
 * Fallbacks: CSS conic beam without WebGL; finished charts and a still beam with
 * prefers-reduced-motion. */
(() => {
  "use strict";
  const lab = document.getElementById("lab");
  const raw = document.getElementById("showcase-data");
  if (!lab || !raw) return;
  let DATA = JSON.parse(raw.textContent); // replaced by newer figures from the server, see refresh()
  const NS = "http://www.w3.org/2000/svg";
  const reduceMQ = matchMedia("(prefers-reduced-motion: reduce)");
  const forceMotion = new URLSearchParams(location.search).has("motion"); // ?motion overrides the OS setting, for testing
  const reduce = { get matches() { return reduceMQ.matches && !forceMotion; } };
  const nf1 = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const nf2 = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 2 });
  const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

  const $ = (id) => document.getElementById(id);
  const chartBox = $("lab-chart"), tip = $("lab-tip");
  const canvas = lab.querySelector(".lab__beam"), lamp = lab.querySelector(".lab__lamp");

  // ---------- formatting ----------
  const pct = (v, sign) => (sign && v > 0 ? "+" : "") + nf1.format(v) + "\u00a0%";
  const period = (p) => {
    const m = /^(\d{4})M(\d{2})$/.exec(p);
    if (m) return `${MONTHS[+m[2] - 1]} ${m[1]}`;
    const q = /^(\d{4})T(\d)$/.exec(p);
    return q ? `T${q[2]} ${q[1]}` : p;
  };
  const short = (name) => {
    if (name === "Nacional" || name === "Total Nacional") return "España";
    const [a, b] = name.split(", ");
    return b && /^(Illes|La)$/.test(b) ? `${b} ${a}` : a;
  };
  const tiny = (name) => ({ "Comunitat Valenciana": "C. Valenciana", "Castilla - La Mancha": "Castilla-La Mancha", "Castilla y León": "Castilla y León" })[name] || name;
  const svg = (tag, attrs = {}, parent) => {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  };
  const ease = (t) => 1 - Math.pow(1 - t, 3);
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

  // ---------- stories ----------
  // Each story builds its chart into chartBox and returns
  // { duration, frame(t) -> target point in chart px, hover(x, y) -> {target, html} | null }.

  function housingStory(W) {
    const H = DATA.housing;
    const rows = H.regions;
    const rowH = W < 560 ? 21 : 24, pad = 8;
    const labelW = Math.min(150, W * (W < 560 ? 0.38 : 0.32)), valueW = W < 560 ? 58 : 64;
    const x0 = labelW + 10, barW = Math.max(40, W - x0 - valueW);
    const max = Math.max(...rows.map((r) => r.v));
    const height = rows.length * rowH + pad * 2;
    const s = svg("svg", { width: W, height, viewBox: `0 0 ${W} ${height}`, role: "img",
      "aria-label": `Variación anual del precio de la vivienda por comunidad autónoma, ${period(H.period)}` }, chartBox);
    const defs = svg("defs", {}, s);
    const g = svg("linearGradient", { id: "bar-grad", x1: 0, x2: 1 }, defs);
    svg("stop", { offset: 0, class: "stop-deep" }, g);
    svg("stop", { offset: 1, class: "stop-light" }, g);
    const items = rows.map((r, i) => {
      const y = pad + i * rowH, w = (r.v / max) * barW, nat = r.name === "Nacional";
      const row = svg("g", { class: "bar" + (nat ? " bar--nat" : "") }, s);
      svg("text", { x: labelW, y: y + rowH * 0.68, "text-anchor": "end", class: "bar__label" }, row).textContent = W < 560 ? tiny(short(r.name)) : short(r.name);
      svg("rect", { x: x0, y: y + rowH * 0.18, width: barW, height: rowH * 0.64, rx: 4, class: "bar__track" }, row);
      const bar = svg("rect", { x: x0, y: y + rowH * 0.18, width: Math.max(w, 2), height: rowH * 0.64, rx: 4, class: "bar__fill" }, row);
      svg("text", { x: x0 + w + 8, y: y + rowH * 0.68, class: "bar__value" }, row).textContent = pct(r.v, true);
      return { row, bar, r, tx: x0 + w, ty: y + rowH / 2 };
    });
    const top = rows.find((r) => r.name !== "Nacional");
    const restIdx = rows.indexOf(top);
    let lit = -1;
    return {
      duration: 0.9 + rows.length * 0.11,
      frame(t) {
        const sweep = clamp(t / 0.86, 0, 1);
        const i = Math.min(rows.length - 1, Math.floor(sweep * rows.length));
        while (lit < i) items[++lit].row.classList.add("is-lit");
        if (t >= 1) items.forEach((it) => it.row.classList.add("is-lit"));
        if (t < 0.86) {
          const it = items[i], f = sweep * rows.length - i;
          return { x: x0 + (it.tx - x0) * ease(clamp(f * 1.6, 0, 1)), y: it.ty };
        }
        const k = ease((t - 0.86) / 0.14), a = items[rows.length - 1], b = items[restIdx];
        return { x: a.tx + (b.tx - a.tx) * k, y: a.ty + (b.ty - a.ty) * k };
      },
      rest: () => ({ x: items[restIdx].tx, y: items[restIdx].ty }),
      hover(x, y) {
        const i = clamp(Math.floor((y - pad) / rowH), 0, rows.length - 1), it = items[i];
        items.forEach((o, j) => o.row.classList.toggle("is-hot", j === i));
        return { target: { x: it.tx, y: it.ty }, html: `<strong>${short(it.r.name)}</strong>${pct(it.r.v, true)} en un año` };
      },
      leave() { items.forEach((o) => o.row.classList.remove("is-hot")); },
    };
  }

  function lineStory(W, series, opts) {
    const height = clamp(Math.round(W * 0.46), 260, 400);
    const m = { l: 44, r: W < 560 ? 64 : 96, t: 18, b: 34 };
    const dates = [...new Set(series.flatMap((s) => s.points.map((p) => p.d)))].sort();
    const all = series.flatMap((s) => s.points.map((p) => p.v));
    const lo = Math.min(0, Math.floor(Math.min(...all))), hi = Math.ceil(Math.max(...all) / 2) * 2;
    const X = (d) => m.l + (dates.indexOf(d) / Math.max(1, dates.length - 1)) * (W - m.l - m.r);
    const Y = (v) => m.t + (1 - (v - lo) / (hi - lo)) * (height - m.t - m.b);
    const s = svg("svg", { width: W, height, viewBox: `0 0 ${W} ${height}`, role: "img", "aria-label": opts.label }, chartBox);
    const defs = svg("defs", {}, s);
    const clip = svg("clipPath", { id: "reveal" }, defs);
    const clipRect = svg("rect", { x: 0, y: 0, width: m.l, height }, clip);
    const step = hi - lo > 8 ? 2 : 1;
    for (let v = lo; v <= hi; v += step) {
      svg("line", { x1: m.l, x2: W - m.r + 8, y1: Y(v), y2: Y(v), class: "grid" + (v === 0 ? " grid--zero" : "") }, s);
      svg("text", { x: m.l - 10, y: Y(v) + 4, "text-anchor": "end", class: "axis" }, s).textContent = v + " %";
    }
    let lastYear = "", lastX = -Infinity, lastLabel = null;
    dates.forEach((d) => {
      const y = d.slice(0, 4), x = X(d);
      if (y !== lastYear) {
        lastYear = y;
        // a partial year squeezed against the next one: keep the full year's label
        if (x - lastX < 60 && lastLabel) lastLabel.remove();
        lastX = x;
        lastLabel = svg("text", { x, y: height - 10, class: "axis", "text-anchor": "middle" }, s);
        lastLabel.textContent = y;
      }
    });
    const lines = series.map((sr, k) => {
      const pts = sr.points.map((p) => [X(p.d), Y(p.v)]);
      const d = "M" + pts.map((p) => p.map((n) => n.toFixed(1)).join(",")).join("L");
      const grp = svg("g", { class: `line line--${k}` }, s);
      if (k === 0) {
        const grad = svg("linearGradient", { id: "area-grad", x1: 0, x2: 0, y1: 0, y2: 1 }, defs);
        svg("stop", { offset: 0, class: "stop-area", "stop-opacity": 0.22 }, grad);
        svg("stop", { offset: 1, class: "stop-area", "stop-opacity": 0 }, grad);
        svg("path", { d: `${d}L${pts.at(-1)[0]},${Y(lo)}L${pts[0][0]},${Y(lo)}Z`, fill: "url(#area-grad)", "clip-path": "url(#reveal)" }, grp);
      }
      svg("path", { d, class: "line__glow", "clip-path": "url(#reveal)" }, grp);
      const path = svg("path", { d, class: "line__path", "clip-path": "url(#reveal)" }, grp);
      const end = svg("g", { class: "line__end" }, grp);
      const last = sr.points.at(-1);
      svg("circle", { cx: pts.at(-1)[0], cy: pts.at(-1)[1], r: 9, class: "line__ring" }, end);
      svg("circle", { cx: pts.at(-1)[0], cy: pts.at(-1)[1], r: 4.5, class: "line__dot" + (last.s ? " line__dot--provisional" : "") }, end);
      const lbl = svg("text", { x: pts.at(-1)[0] + 12, y: pts.at(-1)[1] + 4, class: "line__label" }, end);
      lbl.textContent = (series.length > 1 ? short(sr.name) + " " : "") + pct(last.v);
      return { sr, pts, path, end, lbl };
    });
    // keep end labels of several series apart
    const ends = lines.map((l) => l).sort((a, b) => a.pts.at(-1)[1] - b.pts.at(-1)[1]);
    for (let i = 1; i < ends.length; i++) {
      const prev = +ends[i - 1].lbl.getAttribute("y"), cur = +ends[i].lbl.getAttribute("y");
      if (cur - prev < 15) ends[i].lbl.setAttribute("y", prev + 15);
    }
    let peak = null;
    if (opts.peak) {
      const p = series[0].points.reduce((a, b) => (b.v > a.v ? b : a));
      const px = X(p.d), py = Y(p.v);
      peak = svg("g", { class: "peak" }, s);
      svg("line", { x1: px, x2: px, y1: py - 6, y2: py - 30, class: "peak__line" }, peak);
      svg("text", { x: px, y: py - 36, "text-anchor": "middle", class: "peak__text" }, peak).textContent = `máximo ${pct(p.v)} · ${period(p.p)}`;
      peak.dataset.x = px;
    }
    const main = lines[0];
    const headAt = (x) => { // y of the main line at chart x
      const P = main.pts; if (x <= P[0][0]) return P[0][1];
      for (let i = 1; i < P.length; i++) if (P[i][0] >= x) {
        const f = (x - P[i - 1][0]) / (P[i][0] - P[i - 1][0] || 1); return P[i - 1][1] + (P[i][1] - P[i - 1][1]) * f;
      }
      return P.at(-1)[1];
    };
    const xEnd = main.pts.at(-1)[0];
    return {
      duration: opts.duration,
      frame(t) {
        const x = m.l + (xEnd - m.l + 2) * ease(clamp(t, 0, 1));
        clipRect.setAttribute("width", x + 1);
        lines.forEach((l) => l.end.classList.toggle("is-on", t >= 1));
        if (peak) peak.classList.toggle("is-on", x >= +peak.dataset.x);
        return { x: Math.min(x, xEnd), y: headAt(Math.min(x, xEnd)) };
      },
      rest: () => ({ x: xEnd, y: main.pts.at(-1)[1] }),
      hover(x) {
        const i = clamp(Math.round(((x - m.l) / (W - m.l - m.r)) * (dates.length - 1)), 0, dates.length - 1);
        const d = dates[i];
        const rowsHtml = lines.map((l) => {
          const p = l.sr.points.find((q) => q.d === d);
          return p ? `<span class="tip__row tip__row--${lines.indexOf(l)}">${series.length > 1 ? short(l.sr.name) + ": " : ""}${pct(p.v)}${p.s ? " (" + p.s.toLowerCase() + ")" : ""}</span>` : "";
        }).join("");
        const p0 = main.sr.points.find((q) => q.d === d) || main.sr.points.at(-1);
        return { target: { x: X(p0.d), y: Y(p0.v) }, html: `<strong>${period(p0.p)}</strong>${rowsHtml}` };
      },
      leave() {},
    };
  }

  const STORIES = {
    housing: {
      ask: "¿En qué comunidades sube más el precio de la vivienda?",
      head() {
        const H = DATA.housing, nat = H.regions.find((r) => r.name === "Nacional");
        const regs = H.regions.filter((r) => r.name !== "Nacional");
        return {
          kicker: `Vivienda · Índice de Precios de Vivienda · ${period(H.period)}`,
          figure: pct(nat.v, true),
          text: `Subida anual del precio de la vivienda en España. Donde más sube: ${short(regs[0].name)} (${pct(regs[0].v, true)}). Donde menos: ${short(regs.at(-1).name)} (${pct(regs.at(-1).v, true)}).`,
          source: H,
        };
      },
      build: (W) => housingStory(W),
    },
    cpi: {
      ask: "¿Cómo ha evolucionado la inflación desde 2021?",
      head() {
        const P = DATA.cpi.points, last = P.at(-1), peak = P.reduce((a, b) => (b.v > a.v ? b : a));
        return {
          kicker: `Precios · IPC, tasa anual · ${period(last.p)}${last.s ? " (" + last.s.toLowerCase() + ")" : ""}`,
          figure: pct(last.v),
          text: `Inflación anual en España en ${period(last.p)}. El máximo de la serie desde 2021 fue del ${pct(peak.v)}, en ${period(peak.p)}.`,
          source: DATA.cpi,
        };
      },
      build: (W) => lineStory(W, [{ name: "IPC", points: DATA.cpi.points }],
        { label: "Variación anual del IPC general en España, mensual", peak: true, duration: 3.2 }),
    },
    unemployment: {
      ask: "Compara el paro de las mujeres en Murcia, Madrid y España.",
      head() {
        const S = DATA.unemployment.series;
        const get = (re) => S.find((s) => re.test(s.name));
        const mu = get(/Murcia/), ma = get(/Madrid/), es = get(/Nacional/);
        const lp = mu.points.at(-1);
        return {
          kicker: `Empleo · Encuesta de Población Activa · ${period(lp.p)}`,
          figure: pct(lp.v),
          text: `Tasa de paro de las mujeres en la Región de Murcia, frente al ${pct(ma.points.at(-1).v)} en Madrid y el ${pct(es.points.at(-1).v)} en el conjunto de España.`,
          source: DATA.unemployment,
        };
      },
      build(W) {
        const S = DATA.unemployment.series;
        const order = [/Murcia/, /Madrid/, /Nacional/].map((re) => S.find((s) => re.test(s.name))).filter(Boolean);
        return lineStory(W, order, { label: "Tasa de paro de las mujeres por trimestre: Murcia, Madrid y España", duration: 2.8 });
      },
    },
  };

  // ---------- population pyramid: 50 years in one sweep ----------
  const nf0 = new Intl.NumberFormat("es-ES");
  const pyrStats = (men, women) => {
    const tot = men.map((m, i) => m + women[i]);
    const N = tot.reduce((a, b) => a + b, 0);
    let acc = 0, median = 0;
    for (let i = 0; i < tot.length; i++) { acc += tot[i]; if (acc >= N / 2) { median = i; break; } }
    const old = tot.slice(65).reduce((a, b) => a + b, 0) / N * 100;
    return { N, median, old };
  };

  function pyramidStory(W, ctx) {
    const P = DATA.pyramid, A = P.ages, n = A.length, Y = P.years;
    const height = clamp(Math.round(W * 0.62), 340, 500);
    const mid = W / 2, gap = W < 560 ? 26 : 34, top = 16, bottom = 28;
    const rowH = (height - top - bottom) / n;
    const half = mid - gap / 2 - 8;
    // scale on single ages only: the open group '85+' sums many ages and would flatten the rest
    const max = Math.max(...P.men.flatMap((r) => r.slice(0, -1)), ...P.women.flatMap((r) => r.slice(0, -1)));
    const wOf = (v) => Math.min(1, v / max) * half;
    const s = svg("svg", { width: W, height, viewBox: `0 0 ${W} ${height}`, role: "img",
      "aria-label": `Pirámide de población de España por edad y sexo, ${Y[0]} a ${Y.at(-1)}` }, chartBox);
    const yearTxt = svg("text", { x: 4, y: top + 40, class: "pyr__year" }, s);
    svg("text", { x: mid - gap / 2 - 4, y: height - 8, "text-anchor": "end", class: "pyr__sex pyr__sex--m" }, s).textContent = "Hombres";
    svg("text", { x: mid + gap / 2 + 4, y: height - 8, class: "pyr__sex pyr__sex--w" }, s).textContent = "Mujeres";
    const yOf = (i) => height - bottom - (i + 1) * rowH;
    for (let a = 0; a < n; a += 10) {
      svg("text", { x: mid, y: yOf(a) + rowH, "text-anchor": "middle", class: "axis" }, s).textContent = a;
    }
    svg("text", { x: mid, y: yOf(n - 1) + rowH * 0.9, "text-anchor": "middle", class: "axis" }, s).textContent = "85+";
    const men = [], women = [];
    for (let i = 0; i < n; i++) {
      const y = yOf(i) + 0.5, h = Math.max(1, rowH - 1);
      men.push(svg("rect", { x: mid - gap / 2, y, width: 0, height: h, class: "pyr__m" + (i === n - 1 ? " pyr__open" : "") }, s));
      women.push(svg("rect", { x: mid + gap / 2, y, width: 0, height: h, class: "pyr__w" + (i === n - 1 ? " pyr__open" : "") }, s));
    }
    // ghost outline of the first year, so the change reads at a glance
    const ghost = (side, arr) => {
      const pts = arr.slice(0, -1).map((v, i) => [mid + side * (gap / 2 + wOf(v)), yOf(i) + rowH / 2]);
      svg("path", { d: "M" + pts.map((p) => p.map((q) => q.toFixed(1)).join(",")).join("L"), class: "pyr__ghost" }, s);
    };
    ghost(-1, P.men[0]); ghost(1, P.women[0]);
    svg("text", { x: mid + gap / 2 + wOf(P.women[0][10]) + 6, y: yOf(10) + 3, class: "pyr__ghost-label" }, s).textContent = `${Y[0]}`;

    // scrubber, shown once the sweep is over
    const scrub = document.createElement("label");
    scrub.className = "lab__scrub";
    scrub.innerHTML = `<span>Año</span><input type="range" min="0" max="${Y.length - 1}" step="1" value="${Y.length - 1}" aria-label="Año de la pirámide"><output>${Y.at(-1)}</output>`;
    chartBox.appendChild(scrub);
    const range = scrub.querySelector("input"), out = scrub.querySelector("output");

    let cur = { m: P.men.at(-1), w: P.women.at(-1), year: Y.at(-1) }, modal = 0;
    const draw = (f) => { // f: fractional index into years
      const i = Math.floor(f), k = f - i, j = Math.min(i + 1, Y.length - 1);
      const m = P.men[i].map((v, a) => v + (P.men[j][a] - v) * k);
      const w = P.women[i].map((v, a) => v + (P.women[j][a] - v) * k);
      for (let a = 0; a < n; a++) {
        const mw = wOf(m[a]), ww = wOf(w[a]);
        men[a].setAttribute("x", (mid - gap / 2 - mw).toFixed(1)); men[a].setAttribute("width", mw.toFixed(1));
        women[a].setAttribute("width", ww.toFixed(1));
      }
      const year = Math.round(Y[i] + (Y[j] - Y[i]) * k);
      yearTxt.textContent = year;
      modal = 0; for (let a = 1; a < n - 1; a++) if (m[a] + w[a] > m[modal] + w[modal]) modal = a;
      const st2 = pyrStats(m, w);
      $("lab-title").textContent = `${st2.median} años`;
      $("lab-kicker").textContent = `Población · Estadística Continua de Población · 1 de enero de ${year}`;
      cur = { m, w, year };
      return st2;
    };
    const tipAt = (a) => ({ x: mid + gap / 2 + wOf(cur.w[a]), y: yOf(a) + rowH / 2 });
    range.addEventListener("input", () => {
      st.playing = false; st.hover = null;
      draw(+range.value); out.textContent = Y[+range.value];
      ctx.wake();
    });
    return {
      duration: 5.5,
      frame(t) {
        const e = t < 1 ? t * t * (3 - 2 * t) : 1;
        draw(e * (Y.length - 1));
        scrub.classList.toggle("is-on", t >= 1);
        if (t >= 1) { range.value = Y.length - 1; out.textContent = Y.at(-1); }
        return tipAt(modal);
      },
      rest: () => tipAt(modal),
      hover(x, y) {
        const a = clamp(Math.floor((height - bottom - y) / rowH), 0, n - 1);
        const label = a === n - 1 ? "85 años o más (grupo abierto, barra recortada)" : `${A[a]} años`;
        return { target: tipAt(a), html: `<strong>${label} · ${cur.year}</strong><span class="tip__row tip__row--1">Hombres: ${nf0.format(Math.round(cur.m[a]))}</span><span class="tip__row tip__row--0">Mujeres: ${nf0.format(Math.round(cur.w[a]))}</span>` };
      },
      leave() {},
    };
  }

  // ---------- provinces: a lighthouse sweep over a tile map ----------
  const TILES = {
    "Coruña, A": [0, 0], "Lugo": [1, 0], "Asturias": [2, 0], "Cantabria": [3, 0], "Bizkaia": [4, 0], "Gipuzkoa": [5, 0], "Girona": [9, 0],
    "Pontevedra": [0, 1], "Ourense": [1, 1], "León": [2, 1], "Palencia": [3, 1], "Burgos": [4, 1], "Araba/Álava": [5, 1], "Navarra": [6, 1], "Huesca": [7, 1], "Lleida": [8, 1], "Barcelona": [9, 1],
    "Zamora": [1, 2], "Valladolid": [2, 2], "Segovia": [3, 2], "Soria": [4, 2], "Rioja, La": [5, 2], "Zaragoza": [6, 2], "Tarragona": [8, 2],
    "Salamanca": [1, 3], "Ávila": [2, 3], "Madrid": [3, 3], "Guadalajara": [4, 3], "Cuenca": [5, 3], "Teruel": [6, 3], "Castellón/Castelló": [7, 3],
    "Cáceres": [2, 4], "Toledo": [3, 4], "Ciudad Real": [4, 4], "Albacete": [5, 4], "Valencia/València": [6, 4], "Balears, Illes": [8, 4],
    "Badajoz": [2, 5], "Córdoba": [3, 5], "Jaén": [4, 5], "Murcia": [5, 5], "Alicante/Alacant": [6, 5],
    "Huelva": [1, 6], "Sevilla": [2, 6], "Málaga": [3, 6], "Granada": [4, 6], "Almería": [5, 6],
    "Cádiz": [2, 7], "Ceuta": [3, 8], "Melilla": [5, 8],
    "Santa Cruz de Tenerife": [0, 8], "Palmas, Las": [1, 8],
  };
  const provName = (n) => ({ "Araba/Álava": "Álava", "Santa Cruz de Tenerife": "S. C. Tenerife" })[n] || short(n.split("/")[0]);
  const mix = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
  const NEUTRAL = [63, 63, 70], GAIN = [254, 193, 24], LOSS = [108, 180, 228]; // amber gain, blue loss: tell apart for colour-blind readers
  const tileRGB = (c, maxAbs) => mix(NEUTRAL, c >= 0 ? GAIN : LOSS, Math.sqrt(Math.min(1, Math.abs(c) / maxAbs)));
  const isLight = ([r, g, b]) => (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 > 0.45;

  function provinceStory(W, ctx) {
    const D = DATA.provinces, rows = D.provinces.filter((r) => TILES[r.name]);
    const cols = 10, gapT = W < 560 ? 3 : 5;
    const size = Math.min(66, Math.floor((W - gapT * (cols - 1)) / cols));
    const x0 = Math.max(0, Math.round((W - (cols * size + (cols - 1) * gapT)) / 2));
    const height = 9 * size + 8 * gapT + 8 + 34;
    const maxAbs = Math.max(...rows.map((r) => Math.abs(r.change)));
    const s = svg("svg", { width: W, height, viewBox: `0 0 ${W} ${height}`, role: "img",
      "aria-label": `Variación de la población de cada provincia entre ${D.from.slice(0, 4)} y ${D.to.slice(0, 4)}` }, chartBox);
    const pos = ([c, r]) => ({ x: x0 + c * (size + gapT), y: r * (size + gapT) + (r === 8 ? 8 : 0) });
    // Canarias inset frame, as on printed maps of Spain
    const cf = pos([0, 8]);
    svg("rect", { x: cf.x - 3, y: cf.y - 3, width: 2 * size + gapT + 6, height: size + 6, rx: 8, class: "map__inset" }, s);
    const big = size >= 58;
    const tiles = rows.map((r) => {
      const p = pos(TILES[r.name]);
      const rgb = tileRGB(r.change, maxAbs);
      const g = svg("g", { class: "tile" + (isLight(rgb) ? "" : " tile--dark") }, s);
      const rect = svg("rect", { x: p.x, y: p.y, width: size, height: size, rx: Math.min(10, size * 0.16), fill: `rgb(${rgb.join(" ")})`, class: "tile__box" }, g);
      if (big) svg("text", { x: p.x + 7, y: p.y + 16, class: "tile__name" }, g).textContent = provName(r.name);
      svg("text", { x: p.x + (big ? 7 : size / 2), y: p.y + size - (big ? 9 : size / 2 - 4), "text-anchor": big ? "start" : "middle", class: "tile__value" + (size < 40 ? " tile__value--xs" : "") }, g)
        .textContent = big ? (r.change > 0 ? "+" : "") + nf1.format(r.change) + " %"
          : (r.change > 0 ? "+" : "") + Math.round(r.change); // small tiles: whole numbers, exact figure on tap
      return { r, g, rect, cx: p.x + size / 2, cy: p.y + size / 2 };
    });
    // legend
    const lg = svg("g", { class: "map__legend" }, s), ly = height - 14, lw = Math.min(220, W * 0.45), lx = Math.min(W, x0 + cols * (size + gapT)) - lw;
    const grad = svg("linearGradient", { id: "map-grad" }, svg("defs", {}, s));
    [[0, LOSS], [0.5, NEUTRAL], [1, GAIN]].forEach(([o, c]) => svg("stop", { offset: o, "stop-color": `rgb(${c.join(" ")})` }, grad));
    svg("rect", { x: lx, y: ly - 8, width: lw, height: 6, rx: 3, fill: "url(#map-grad)" }, lg);
    svg("text", { x: lx, y: ly + 10, class: "axis" }, lg).textContent = "pierde población";
    svg("text", { x: lx + lw, y: ly + 10, "text-anchor": "end", class: "axis" }, lg).textContent = "gana";

    // the beam reveals tiles as it turns, like a real lighthouse
    const o = ctx.origin();
    tiles.forEach((t) => { t.a = Math.atan2(-(t.cy - o.y), t.cx - o.x); });
    const aMax = Math.max(...tiles.map((t) => t.a)) + 0.12, aMin = Math.min(...tiles.map((t) => t.a)) - 0.12;
    const worst = tiles.reduce((a, b) => (b.r.change < a.r.change ? b : a));
    return {
      duration: 3.6,
      frame(t) {
        if (t >= 1) { tiles.forEach((x) => x.g.classList.add("is-lit")); return { x: worst.cx, y: worst.cy }; }
        const a = aMax - (aMax - aMin) * ease(t);
        tiles.forEach((x) => x.g.classList.toggle("is-lit", x.a >= a));
        return { angle: a, reach: Math.hypot(W, height) * 0.6 };
      },
      rest: () => ({ x: worst.cx, y: worst.cy }),
      hover(x, y) {
        const hit = tiles.find((t) => Math.abs(x - t.cx) <= size / 2 + gapT / 2 && Math.abs(y - t.cy) <= size / 2 + gapT / 2);
        tiles.forEach((t) => t.g.classList.toggle("is-hot", t === hit));
        if (!hit) return null;
        const r = hit.r;
        return { target: { x: hit.cx, y: hit.cy }, html: `<strong>${provName(r.name)}</strong>${(r.change > 0 ? "+" : "") + nf1.format(r.change)} % desde ${D.from.slice(0, 4)}<span class="muted-tip">${nf0.format(r.from)} → ${nf0.format(r.to)} habitantes</span>` };
      },
      leave() { tiles.forEach((t) => t.g.classList.remove("is-hot")); },
    };
  }

  STORIES.pyramid = {
    ask: "¿Cómo ha envejecido la población de España en los últimos 50 años?",
    head() {
      const P = DATA.pyramid, a = pyrStats(P.men[0], P.women[0]), b = pyrStats(P.men.at(-1), P.women.at(-1));
      return {
        kicker: `Población · Estadística Continua de Población · 1 de enero de ${P.years.at(-1)}`,
        figure: `${b.median} años`,
        text: `Edad mediana de la población de España. En ${P.years[0]} era de ${a.median} años. Las personas de 65 años o más han pasado del ${pct(a.old)} al ${pct(b.old)} del total.`,
        source: P,
      };
    },
    build: (W, ctx) => pyramidStory(W, ctx),
  };
  STORIES.provinces = {
    ask: "¿Qué provincias han perdido población desde 2002?",
    head() {
      const D = DATA.provinces, R = D.provinces;
      const lost = R.filter((r) => r.change < 0).length;
      const lo = R.reduce((a, b) => (b.change < a.change ? b : a)), hi = R.reduce((a, b) => (b.change > a.change ? b : a));
      return {
        kicker: `Población · Estadística Continua de Población · ${D.from.slice(0, 4)}–${D.to.slice(0, 4)}`,
        figure: `${lost} de ${R.length}`,
        text: `provincias tienen hoy menos habitantes que en ${D.from.slice(0, 4)}. ${provName(lo.name)} ha perdido el ${pct(-lo.change)}; ${provName(hi.name)} ha ganado un ${pct(hi.change)}.`,
        source: D,
      };
    },
    build: (W, ctx) => provinceStory(W, ctx),
  };

  // ---------- trips: tourists moving between provinces, measured with mobile phones ----------
  function tileGrid(W, extra) {
    const cols = 10, gapT = W < 560 ? 3 : 5;
    const size = Math.min(66, Math.floor((W - gapT * (cols - 1)) / cols));
    const x0 = Math.max(0, Math.round((W - (cols * size + (cols - 1) * gapT)) / 2));
    const pos = ([c, r]) => ({ x: x0 + c * (size + gapT), y: r * (size + gapT) + (r === 8 ? 8 : 0) });
    return { cols, gapT, size, x0, pos, height: 9 * size + 8 * gapT + 8 + extra };
  }
  const millions = (v) => nf1.format(v / 1e6) + " millones";
  const MONTHS_LONG = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
  const monthLong = (p) => `${MONTHS_LONG[+p.slice(5) - 1]} de ${p.slice(0, 4)}`; // '2026M08' -> 'agosto de 2026'
  const times = (r) => nf1.format(r) + " ×";

  function tripsStory(W, ctx) {
    const T = DATA.trips, M = T.months, n = M.length, P = T.provinces;
    const { cols, gapT, size, x0, pos, height } = tileGrid(W, 34);
    const peak = T.total.indexOf(Math.max(...T.total));
    const avg = T.inbound.map((r) => r.reduce((a, b) => a + b, 0) / n);
    const s = svg("svg", { width: W, height, viewBox: `0 0 ${W} ${height}`, role: "img", class: "trips",
      "aria-label": `Turistas que viajan entre provincias cada mes, de ${period(M[0])} a ${period(M.at(-1))}` }, chartBox);
    const cf = pos([0, 8]);
    svg("rect", { x: cf.x - 3, y: cf.y - 3, width: 2 * size + gapT + 6, height: size + 6, rx: 8, class: "map__inset" }, s);
    const mp = pos([6, 0]);
    const monthTxt = svg("text", { x: mp.x, y: mp.y + size * 0.78, class: "trips__month" }, s);
    const big = size >= 58;
    const tiles = [];
    P.forEach((name, i) => {
      if (!TILES[name]) return;
      const p = pos(TILES[name]);
      const g = svg("g", { class: "tile is-lit" }, s);
      const rect = svg("rect", { x: p.x, y: p.y, width: size, height: size, rx: Math.min(10, size * 0.16), class: "tile__box" }, g);
      if (big) svg("text", { x: p.x + 7, y: p.y + 16, class: "tile__name" }, g).textContent = provName(name);
      const val = svg("text", { x: p.x + (big ? 7 : size / 2), y: p.y + size - (big ? 9 : size / 2 - 4), "text-anchor": big ? "start" : "middle",
        class: "tile__value" + (size < 40 ? " tile__value--xs" : "") }, g);
      tiles.push({ i, g, rect, val, cx: p.x + size / 2, cy: p.y + size / 2 });
    });
    const at = {}; tiles.forEach((t) => { at[t.i] = t; });
    // routes: a soft curve from origin to destination, with dots running along it
    const layer = svg("g", { class: "flows" }, s);
    const maxV = Math.max(...T.flows.flatMap((f) => f.v));
    const flows = T.flows.filter((f) => at[f.o] && at[f.d]).map((f) => {
      const a = at[f.o], b = at[f.d], dx = b.cx - a.cx, dy = b.cy - a.cy, len = Math.hypot(dx, dy) || 1;
      const bend = Math.min(0.32, 18 / Math.sqrt(len)) * len; // short hops bend more, so they show
      const c = { x: (a.cx + b.cx) / 2 - (dy / len) * bend, y: (a.cy + b.cy) / 2 + (dx / len) * bend };
      const d = `M${a.cx.toFixed(1)},${a.cy.toFixed(1)} Q${c.x.toFixed(1)},${c.y.toFixed(1)} ${b.cx.toFixed(1)},${b.cy.toFixed(1)}`;
      return { f, line: svg("path", { d, class: "flow" }, layer), dots: svg("path", { d, class: "flow__dots" }, layer) };
    });
    // legend
    const lg = svg("g", { class: "map__legend" }, s), ly = height - 14, lw = Math.min(280, W * 0.62), lx = Math.min(W, x0 + cols * (size + gapT)) - lw;
    const grad = svg("linearGradient", { id: "trips-grad" }, svg("defs", {}, s));
    [[0, LOSS], [0.5, NEUTRAL], [1, GAIN]].forEach(([o, c]) => svg("stop", { offset: o, "stop-color": `rgb(${c.join(" ")})` }, grad));
    svg("rect", { x: lx, y: ly - 8, width: lw, height: 6, rx: 3, fill: "url(#trips-grad)" }, lg);
    svg("text", { x: lx, y: ly + 10, class: "axis" }, lg).textContent = lw < 200 ? "menos que en un mes medio" : "menos turistas que en un mes medio";
    svg("text", { x: lx + lw, y: ly + 10, "text-anchor": "end", class: "axis" }, lg).textContent = "más";

    const scrub = document.createElement("label");
    scrub.className = "lab__scrub";
    scrub.innerHTML = `<span>Mes</span><input type="range" min="0" max="${n - 1}" step="1" value="${peak}" aria-label="Mes"><output>${period(M[peak])}</output>`;
    chartBox.appendChild(scrub);
    const range = scrub.querySelector("input"), out = scrub.querySelector("output");

    let cur = peak, topTile = tiles[0];
    const lerp = (arr, f) => { const i = Math.floor(f), j = Math.min(i + 1, n - 1); return arr[i] + (arr[j] - arr[i]) * (f - i); };
    const draw = (f) => {
      cur = Math.round(f);
      let best = -1;
      tiles.forEach((t) => {
        const v = lerp(T.inbound[t.i], f), ratio = avg[t.i] ? v / avg[t.i] : 1;
        const rgb = tileRGB(Math.log2(Math.max(ratio, 0.05)), 1.1);
        t.rect.setAttribute("fill", `rgb(${rgb.join(" ")})`);
        t.g.classList.toggle("tile--dark", !isLight(rgb));
        t.val.textContent = big ? times(ratio) : nf1.format(ratio);
        if (v > best) { best = v; topTile = t; }
      });
      flows.forEach(({ f: fl, line, dots }) => {
        const k = Math.sqrt(lerp(fl.v, f) / maxV), w = 0.8 + (size / 66) * 11 * k;
        line.setAttribute("stroke-width", w.toFixed(2)); line.setAttribute("opacity", (0.25 + 0.55 * k).toFixed(2));
        dots.setAttribute("stroke-width", (1.6 + w * 0.5).toFixed(2)); dots.setAttribute("opacity", (0.45 + 0.55 * k).toFixed(2));
      });
      monthTxt.textContent = period(M[cur]);
      $("lab-title").textContent = millions(lerp(T.total, f));
      $("lab-kicker").textContent = `Turismo · Medición del turismo con teléfonos móviles · ${period(M[cur])}`;
    };
    range.addEventListener("input", () => {
      st.playing = false; st.hover = null;
      draw(+range.value); out.textContent = period(M[+range.value]);
      ctx.wake();
    });
    const focus = (i) => {
      layer.classList.toggle("has-focus", i !== null);
      flows.forEach((x) => { const on = x.f.d === i; x.line.classList.toggle("is-focus", on); x.dots.classList.toggle("is-focus", on); });
    };
    return {
      duration: 6.5,
      frame(t) {
        draw((t < 1 ? t * t * (3 - 2 * t) : 1) * peak); // the months play up to the busiest one
        scrub.classList.toggle("is-on", t >= 1);
        if (t >= 1) { range.value = peak; out.textContent = period(M[peak]); }
        return { x: topTile.cx, y: topTile.cy };
      },
      rest: () => ({ x: topTile.cx, y: topTile.cy }),
      hover(x, y) {
        const hit = tiles.find((t) => Math.abs(x - t.cx) <= size / 2 + gapT / 2 && Math.abs(y - t.cy) <= size / 2 + gapT / 2);
        tiles.forEach((t) => t.g.classList.toggle("is-hot", t === hit));
        focus(hit ? hit.i : null);
        if (!hit) return null;
        const v = T.inbound[hit.i][cur], ratio = avg[hit.i] ? v / avg[hit.i] : 1;
        const from = (T.from[hit.i][cur] || []).map(([o]) => provName(P[o])).join(", ");
        return { target: { x: hit.cx, y: hit.cy }, html: `<strong>${provName(P[hit.i])} · ${period(M[cur])}</strong>${nf0.format(v)} turistas de otras provincias<span class="muted-tip">${nf1.format(ratio)} veces los de un mes medio</span>${from ? `<span class="muted-tip">Llegan sobre todo de ${from}</span>` : ""}` };
      },
      leave() { tiles.forEach((t) => t.g.classList.remove("is-hot")); focus(null); },
    };
  }

  // ---------- tourist homes: 100 houses, lit by the lighthouse ----------
  const housePath = (x, y, h) => `M${x},${y + h * 0.45}L${x + h / 2},${y}L${x + h},${y + h * 0.45}V${y + h}H${x}Z`;

  function homesStory(W, ctx) {
    const H = DATA.homes, R = H.top.slice(0, 10), spain = { name: "España", province: "", pct: H.spain.pct, homes: H.spain.homes };
    const narrow = W < 620;
    const gw = narrow ? Math.min(W, 320) : Math.min(330, Math.round(W * 0.44));
    const cell = gw / 10, hs = cell * 0.74, capH = 58;
    const gx = narrow ? Math.round((W - gw) / 2) : 0, gy = capH;
    const rowH = narrow ? 30 : 33;
    const lx = narrow ? 0 : gw + 40, lw = W - lx, ly = narrow ? gy + gw + 22 : gy + 4;
    const height = Math.max(gy + gw + 6, ly + R.length * rowH + 4);
    const s = svg("svg", { width: W, height, viewBox: `0 0 ${W} ${height}`, role: "img",
      "aria-label": `Porcentaje de viviendas turísticas en los municipios con más, ${period(H.period)}` }, chartBox);
    const name = svg("text", { x: gx, y: 22, class: "homes__name" }, s);
    const sub = svg("text", { x: gx, y: 44, class: "homes__sub" }, s);
    const houses = [];
    for (let k = 0; k < 100; k++) {
      const x = gx + (k % 10) * cell + (cell - hs) / 2, y = gy + Math.floor(k / 10) * cell + (cell - hs) / 2;
      svg("path", { d: housePath(x, y, hs), class: "house" }, s);
      houses.push({ lit: svg("path", { d: housePath(x, y, hs), class: "house__lit", opacity: 0 }, s), x, y, cx: x + hs / 2, cy: y + hs / 2 });
    }
    // the last, partly lit house fills from the bottom, like a level, so 23,6 reads as 23 houses and most of one more
    const clip = svg("clipPath", { id: "house-level" }, svg("defs", {}, s));
    const level = svg("rect", { x: 0, y: 0, width: hs, height: 0 }, clip);
    const part = svg("path", { d: "", class: "house__lit house__lit--part", "clip-path": "url(#house-level)" }, s);
    const maxPct = R[0].pct;
    const barX = lx + (narrow ? 150 : Math.min(190, lw * 0.5)), barW = Math.max(40, lw - (barX - lx) - 58);
    const rows = R.map((r, j) => {
      const y = ly + j * rowH, g = svg("g", { class: "hrow" }, s);
      svg("text", { x: lx, y: y + 13, class: "hrow__name" }, g).textContent = `${j + 1}. ${r.name}`;
      svg("text", { x: lx + 18, y: y + 26, class: "hrow__prov" }, g).textContent = r.province;
      svg("rect", { x: barX, y: y + 6, width: Math.max(2, (r.pct / maxPct) * barW), height: 8, rx: 4, class: "hrow__bar" }, g);
      svg("text", { x: barX + (r.pct / maxPct) * barW + 6, y: y + 14, class: "hrow__val" }, g).textContent = pct(r.pct);
      return { g, r, y, end: { x: barX + (r.pct / maxPct) * barW, y: y + 10 } };
    });
    let shown = R[0], value = R[0].pct, active = 0;
    const paint = (v, place, j) => {
      value = v; shown = place; active = j;
      const full = Math.floor(v), frac = v - full;
      houses.forEach((h, k) => h.lit.setAttribute("opacity", k < full ? 1 : 0));
      const h = houses[Math.min(full, 99)];
      part.setAttribute("d", full < 100 && frac > 0.01 ? housePath(h.x, h.y, hs) : "");
      level.setAttribute("x", h.x); level.setAttribute("width", hs);
      level.setAttribute("y", (h.y + hs * (1 - frac)).toFixed(2)); level.setAttribute("height", (hs * frac).toFixed(2));
      name.textContent = place.province ? `${place.name} · ${place.province}` : place.name;
      sub.textContent = `De cada 100 viviendas, ${nf1.format(v)} son turísticas`;
      rows.forEach((row, i) => row.g.classList.toggle("is-on", i === j));
      $("lab-title").textContent = pct(v);
    };
    const litEdge = () => houses[clamp(Math.ceil(value) - 1, 0, 99)];
    const STEP0 = 0.2, steps = R.length;
    return {
      duration: 7,
      frame(t) {
        if (t >= 1) { paint(R[0].pct, R[0], 0); return litEdge(); }
        if (t < STEP0) { paint(ease(t / STEP0) * spain.pct, spain, -1); return litEdge(); }
        // then the ranking from 10th to 1st, each step growing from the one before
        const u = ((t - STEP0) / (1 - STEP0)) * steps, j = steps - 1 - Math.min(steps - 1, Math.floor(u));
        const prev = j === steps - 1 ? spain.pct : R[j + 1].pct, k = ease(clamp((u - Math.floor(u)) / 0.6, 0, 1));
        paint(prev + (R[j].pct - prev) * k, R[j], j);
        return litEdge();
      },
      rest: () => litEdge(),
      hover(x, y) {
        const j = rows.findIndex((row) => x >= lx && y >= row.y && y < row.y + rowH);
        if (j < 0) return null;
        const r = R[j];
        paint(r.pct, r, j); ctx.wake();
        return { target: rows[j].end, html: `<strong>${r.name} · ${r.province}</strong>${pct(r.pct)} de las viviendas son turísticas<span class="muted-tip">${nf0.format(r.homes)} viviendas turísticas · cerca de 1 de cada ${Math.round(100 / r.pct)}</span>` };
      },
      leave() { paint(R[0].pct, R[0], 0); },
    };
  }

  STORIES.trips = {
    ask: "¿Cómo se mueven los turistas entre provincias a lo largo del año?",
    needs: "trips",
    head() {
      const T = DATA.trips, M = T.months, n = M.length;
      const peak = T.total.indexOf(Math.max(...T.total)), low = T.total.indexOf(Math.min(...T.total));
      const ratio = T.inbound.map((r, i) => ({ i, r: r[peak] / (r.reduce((a, b) => a + b, 0) / n) }));
      ratio.sort((a, b) => b.r - a.r);
      const hi = ratio[0], lo = ratio.at(-1);
      return {
        kicker: `Turismo · Medición del turismo con teléfonos móviles · ${period(M[peak])}`,
        figure: millions(T.total[peak]),
        text: `de viajes de turistas entre provincias en ${monthLong(M[peak])}, frente a ${millions(T.total[low])} en ${monthLong(M[low])}. ${provName(T.provinces[hi.i])} recibe ${nf1.format(hi.r)} veces los turistas de un mes medio; ${provName(T.provinces[lo.i])}, solo ${nf1.format(lo.r)}.`,
        source: T,
      };
    },
    build: (W, ctx) => tripsStory(W, ctx),
  };
  STORIES.homes = {
    ask: "¿Dónde hay más viviendas turísticas en España?",
    needs: "homes",
    head() {
      const H = DATA.homes, r = H.top[0];
      return {
        kicker: `Vivienda · Viviendas turísticas en España · ${period(H.period)}`,
        figure: pct(r.pct),
        text: `de las viviendas de ${r.name} (${r.province}) son turísticas: cerca de 1 de cada ${Math.round(100 / r.pct)}. En el conjunto de España, el ${pct(H.spain.pct)} (${nf0.format(H.spain.homes)} viviendas). Ranking de municipios con al menos ${nf0.format(H.min_homes)} viviendas turísticas.`,
        source: H,
      };
    },
    build: (W, ctx) => homesStory(W, ctx),
  };

  // ---------- water: one glass per region, filled to its litres per person and day ----------
  const REGION_TILES = {
    "Galicia": [0, 0], "Asturias, Principado de": [1, 0], "Cantabria": [2, 0], "País Vasco": [3, 0], "Navarra, Comunidad Foral de": [4, 0],
    "Castilla y León": [2, 1], "Rioja, La": [3, 1], "Aragón": [4, 1], "Cataluña": [5, 1],
    "Extremadura": [1, 2], "Madrid, Comunidad de": [2, 2], "Castilla - La Mancha": [3, 2], "Comunitat Valenciana": [4, 2], "Balears, Illes": [5, 2],
    "Canarias": [0, 3], "Andalucía": [2, 3], "Murcia, Región de": [3, 3],
  };
  const REGION_ABBR = { "Galicia": "GAL", "Asturias, Principado de": "AST", "Cantabria": "CAN", "País Vasco": "PV", "Navarra, Comunidad Foral de": "NAV",
    "Castilla y León": "CyL", "Rioja, La": "RIO", "Aragón": "ARA", "Cataluña": "CAT", "Extremadura": "EXT", "Madrid, Comunidad de": "MAD",
    "Castilla - La Mancha": "CLM", "Comunitat Valenciana": "CV", "Balears, Illes": "BAL", "Canarias": "CNR", "Andalucía": "AND", "Murcia, Región de": "MUR" };
  const regionName = (n) => tiny(short(n));
  const euro = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const CHEAP = [190, 232, 255], DEAR = [14, 98, 176]; // clear water when cheap, deep blue when expensive
  const glassPath = (x, y, w, h) => {
    const d = w * 0.12, r = Math.min(6, w * 0.12);
    return `M${x},${y}L${x + w},${y}L${x + w - d},${y + h - r}Q${x + w - d},${y + h} ${x + w - d - r},${y + h}` +
      `L${x + d + r},${y + h}Q${x + d},${y + h} ${x + d},${y + h - r}Z`;
  };
  const wavePath = (x0, x1, wl, amp, depth) => { // a sine-like surface at y = 0, filled down to depth
    let d = `M${x0},${depth}L${x0},0`;
    for (let x = x0; x < x1; x += wl) d += `Q${x + wl / 4},${-amp} ${x + wl / 2},0T${x + wl},0`;
    return d + `L${x1},${depth}Z`;
  };

  function waterStory(W, ctx) {
    const D = DATA.water, regions = D.regions.filter((r) => REGION_TILES[r.name]);
    const cols = 6, gap = W < 560 ? 6 : 12;
    const cell = Math.min(118, Math.floor((W - gap * (cols - 1)) / cols));
    const roomy = cell >= 84, cellH = Math.round(cell * (roomy ? 1.22 : 1.3));
    const x0 = Math.max(0, Math.round((W - (cols * cell + (cols - 1) * gap)) / 2));
    const stacked = W < 600; // phones: the average mark gets its own line above the price legend
    const height = 4 * cellH + 3 * gap + 8 + 46 + (stacked ? 22 : 0);
    const s = svg("svg", { width: W, height, viewBox: `0 0 ${W} ${height}`, role: "img",
      "aria-label": `Litros de agua por persona y día en los hogares de cada comunidad autónoma, y su precio, ${D.period}` }, chartBox);
    const defs = svg("defs", {}, s);
    const pos = ([c, r]) => ({ x: x0 + c * (cell + gap), y: r * (cellH + gap) + (r === 3 && c === 0 ? 8 : 0) });
    const cf = pos([0, 3]);
    svg("rect", { x: cf.x - 4, y: cf.y - 6, width: cell + 8, height: cellH + 2, rx: 10, class: "map__inset" }, s);

    const SCALE = Math.max(200, ...regions.map((r) => r.litres)); // litres that fill a glass to the brim
    const prices = regions.map((r) => r.price), pMin = Math.min(...prices), pMax = Math.max(...prices);
    const byPrice = [...regions].sort((a, b) => a.price - b.price);
    const gw = Math.round(cell * 0.58), gh = Math.round(cell * 0.78), wl = Math.max(10, Math.round(gw / 2.2));
    const glasses = regions.map((r, i) => {
      const p = pos(REGION_TILES[r.name]);
      const gx = p.x + (cell - gw) / 2, gy = p.y + 4;
      const g = svg("g", { class: "glass" }, s);
      const clip = svg("clipPath", { id: `glass-${i}` }, defs);
      svg("path", { d: glassPath(gx, gy, gw, gh) }, clip);
      svg("path", { d: glassPath(gx, gy, gw, gh), class: "glass__back" }, g);
      const rgb = mix(CHEAP, DEAR, pMax > pMin ? (r.price - pMin) / (pMax - pMin) : 0.5);
      const inside = svg("g", { "clip-path": `url(#glass-${i})` }, g);
      const level = svg("g", { transform: `translate(0 ${gy + gh + 6})` }, inside);
      const span = [gx - 3 * wl, gx + gw + 2 * wl];
      svg("path", { d: wavePath(...span, wl, 2.2, gh + 12), class: "water__wave water__wave--back", style: `--wl:${wl}px`, fill: `rgb(${mix(rgb, [255, 255, 255], 0.35).join(" ")})` }, level);
      svg("path", { d: wavePath(...span, wl, 2.6, gh + 12), class: "water__wave", style: `--wl:${wl}px`, fill: `rgb(${rgb.join(" ")})` }, level);
      // Spain's average, as a mark on every glass
      const avgY = gy + gh * (1 - D.spain.litres / SCALE);
      svg("line", { x1: gx + 3, x2: gx + gw - 3, y1: avgY, y2: avgY, class: "glass__avg" }, g);
      svg("path", { d: glassPath(gx, gy, gw, gh), class: "glass__rim" }, g);
      const ty = gy + gh + (roomy ? 17 : 13);
      svg("text", { x: p.x + cell / 2, y: ty, "text-anchor": "middle", class: "glass__name" }, g).textContent = roomy ? regionName(r.name) : REGION_ABBR[r.name];
      const val = svg("text", { x: p.x + cell / 2, y: ty + (roomy ? 16 : 13), "text-anchor": "middle", class: "glass__value" }, g);
      val.textContent = `${nf0.format(r.litres)} l`;
      return { r, g, level, gx, gy, cx: p.x + cell / 2, cy: gy + gh / 2, top: (f) => gy + gh * (1 - f * r.litres / SCALE),
        hit: (x, y) => x >= p.x - gap / 2 && x <= p.x + cell + gap / 2 && y >= p.y - gap / 2 && y <= p.y + cellH + gap / 2 };
    });
    const fill = (G, f) => G.level.setAttribute("transform", `translate(0 ${G.top(f).toFixed(1)})`);

    // legend: price colour, and the national mark
    const lg = svg("g", { class: "map__legend" }, s), ly = height - 16, lw = Math.min(230, W * 0.5);
    const lx = Math.min(W, x0 + cols * cell + (cols - 1) * gap) - lw;
    const grad = svg("linearGradient", { id: "water-grad" }, defs);
    [[0, CHEAP], [1, DEAR]].forEach(([o, c]) => svg("stop", { offset: o, "stop-color": `rgb(${c.join(" ")})` }, grad));
    svg("rect", { x: lx, y: ly - 8, width: lw, height: 6, rx: 3, fill: "url(#water-grad)" }, lg);
    svg("text", { x: lx, y: ly + 10, class: "axis" }, lg).textContent = `${euro.format(pMin)} €/m³`;
    svg("text", { x: lx + lw, y: ly + 10, "text-anchor": "end", class: "axis" }, lg).textContent = `${euro.format(pMax)} €/m³`;
    svg("text", { x: lx + lw / 2, y: ly - 13, "text-anchor": "middle", class: "axis" }, lg).textContent = "precio del agua";
    const ay = stacked ? ly - 34 : ly - 5;
    svg("line", { x1: x0, x2: x0 + 18, y1: ay, y2: ay, class: "glass__avg" }, lg);
    svg("text", { x: x0 + 24, y: ay + 4, class: "axis" }, lg).textContent = `media de España: ${nf0.format(D.spain.litres)} l`;

    // the beam turns and each glass fills as the light reaches it
    const o = ctx.origin();
    glasses.forEach((G) => { G.a = Math.atan2(-(G.cy - o.y), G.cx - o.x); });
    const aMax = Math.max(...glasses.map((G) => G.a)) + 0.1, aMin = Math.min(...glasses.map((G) => G.a)) - 0.1;
    const SWEEP = 0.72;
    glasses.forEach((G) => { G.t0 = ((aMax - G.a) / (aMax - aMin)) * SWEEP; });
    const top = glasses.reduce((a, b) => (b.r.litres > a.r.litres ? b : a));
    const restAt = { x: top.cx, y: top.top(1) };
    return {
      duration: 5,
      frame(t) {
        glasses.forEach((G) => fill(G, t >= 1 ? 1 : ease(clamp((t - G.t0) / 0.28, 0, 1))));
        if (t >= SWEEP) return restAt;
        return { angle: aMax - (aMax - aMin) * (t / SWEEP), reach: Math.hypot(W, height) * 0.6 };
      },
      rest: () => restAt,
      hover(x, y) {
        const hit = glasses.find((G) => G.hit(x, y));
        glasses.forEach((G) => G.g.classList.toggle("is-hot", G === hit));
        if (!hit) return null;
        const r = hit.r, rank = byPrice.indexOf(r) + 1;
        const cheap = rank <= byPrice.length / 2 ? `la ${rank}.ª más barata` : `la ${byPrice.length + 1 - rank}.ª más cara`;
        return { target: { x: hit.cx, y: hit.top(1) },
          html: `<strong>${regionName(r.name)} · ${D.period}</strong>${nf0.format(r.litres)} litros por persona y día<span class="muted-tip">Agua a ${euro.format(r.price)} €/m³: ${cheap} de ${byPrice.length}</span>` };
      },
      leave() { glasses.forEach((G) => G.g.classList.remove("is-hot")); },
    };
  }

  STORIES.water = {
    ask: "¿Cuánta agua gastamos en casa y cuánto nos cuesta, comunidad a comunidad?",
    needs: "water",
    head() {
      const D = DATA.water, R = D.regions, most = R[0], least = R.at(-1);
      const byPrice = [...R].sort((a, b) => a.price - b.price), cheap = byPrice[0], dear = byPrice.at(-1);
      return {
        kicker: `Agua · Estadística sobre el Suministro y Saneamiento del Agua · ${D.period}`,
        figure: `${nf0.format(D.spain.litres)} litros`,
        text: `de agua por persona y día gastan los hogares en España. En ${regionName(most.name)}, ${nf0.format(most.litres)}; en ${regionName(least.name)}, ${nf0.format(least.litres)}. Y el metro cúbico cuesta de ${euro.format(cheap.price)} € en ${regionName(cheap.name)} a ${euro.format(dear.price)} € en ${regionName(dear.name)}.`,
        source: { url: D.url, table: D.table, label: `series de suministro de agua (tabla ${D.table} montada por FaroINE)` },
      };
    },
    build: (W, ctx) => waterStory(W, ctx),
  };

  // ---------- beam renderer ----------
  const VERT = `#version 300 es
in vec2 p; void main(){ gl_Position = vec4(p, 0., 1.); }`;
  const FRAG = `#version 300 es
precision highp float;
uniform vec2 R; uniform float T; uniform vec2 O; uniform float A; uniform vec2 G; uniform float ON;
out vec4 C;
float h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.-2.*f);
  return mix(mix(h(i), h(i+vec2(1,0)), f.x), mix(h(i+vec2(0,1)), h(i+vec2(1,1)), f.x), f.y); }
float fbm(vec2 p){ float s = 0., m = .5; for (int i = 0; i < 5; i++){ s += m*n(p); p = p*2.03 + 7.1; m *= .5; } return s; }
void main(){
  vec2 p = gl_FragCoord.xy; float S = R.y;
  vec2 d = p - O; float dist = length(d) / S;
  float da = abs(mod(atan(d.y, d.x) - A + 3.14159265, 6.2831853) - 3.14159265);
  float w = .085 + .02 * sin(T * .7);
  float cone = smoothstep(w, 0., da); cone *= cone;
  float core = smoothstep(w * .28, 0., da);
  float fog = fbm(p / S * 2.6 + vec2(T * .045, -T * .02)) * .9 + .35;
  float fall = 1. / (1. + dist * dist * 1.25);
  float beam = (cone * .5 + core * .3) * fog * fall * ON;
  vec2 g = p / S * 90. + vec2(T * 1.3, T * .4); vec2 cell = floor(g);
  float mote = step(.975, h(cell)) * smoothstep(.45, .0, length(fract(g) - .5)) * (.55 + .45 * sin(T * 2.3 + h(cell) * 40.));
  float dust = mote * cone * fall * 1.4 * ON;
  float lampGlow = exp(-length(d) / S * 30.) * 1.6 + exp(-length(d) / S * 5.) * .22;
  float spot = exp(-length(p - G) / S * 11.) * .45 * ON;
  // FaroINE dark (#18181b) with its --glow-dark: amber top left, red bottom right
  vec2 u = p / R;
  vec3 bg = vec3(.094, .094, .106) + vec3(.012) * fbm(p / S * 1.2 + T * .008);
  bg += vec3(1., .76, .09) * .07 * smoothstep(.75, 0., length((u - vec2(0., 1.)) * vec2(1., .8)));
  bg += vec3(.79, .11, .15) * .08 * smoothstep(.7, 0., length(u - vec2(1., 0.)));
  float stars = step(.9985, h(floor(p / 2.))) * (.4 + .6 * sin(T + h(floor(p)) * 9.)) * (p.y / R.y);
  vec3 amber = vec3(1., .91, .68); // the logo's beam, light yellow #fee8ad
  vec3 col = bg + amber * (beam + lampGlow + spot) + vec3(1., .93, .8) * dust * .8 + vec3(.9) * stars * .15;
  col = 1. - exp(-col * 1.35);
  C = vec4(col, 1.);
}`;

  function makeGL() {
    const gl = canvas.getContext("webgl2", { antialias: false, premultipliedAlpha: false, powerPreference: "low-power" });
    if (!gl) return null;
    const sh = (type, src) => {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    try {
      const prog = gl.createProgram();
      gl.attachShader(prog, sh(gl.VERTEX_SHADER, VERT));
      gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FRAG));
      gl.linkProgram(prog);
      if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
      gl.useProgram(prog);
      const buf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
      const loc = gl.getAttribLocation(prog, "p");
      gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
      const u = Object.fromEntries(["R", "T", "O", "A", "G", "ON"].map((k) => [k, gl.getUniformLocation(prog, k)]));
      return {
        draw(s) {
          gl.viewport(0, 0, canvas.width, canvas.height);
          gl.uniform2f(u.R, canvas.width, canvas.height); gl.uniform1f(u.T, s.time);
          gl.uniform2f(u.O, s.ox, s.oy); gl.uniform1f(u.A, s.angle);
          gl.uniform2f(u.G, s.gx, s.gy); gl.uniform1f(u.ON, s.on);
          gl.drawArrays(gl.TRIANGLES, 0, 3);
        },
      };
    } catch (e) { console.warn("FaroINE beam: WebGL2 shader failed, using CSS beam.", e); return null; }
  }
  const gl = makeGL();
  if (!gl) lab.classList.add("lab--css");

  // ---------- state and loop ----------
  const st = { story: null, key: "housing", t0: 0, playing: false, hover: null,
    angle: 0.6, vel: 0, on: 0, time: 0, dpr: 1, visible: false, started: false };

  function resize() {
    st.dpr = Math.min(devicePixelRatio || 1, 1.5);
    const r = lab.getBoundingClientRect();
    canvas.width = Math.round(r.width * st.dpr); canvas.height = Math.round(r.height * st.dpr);
  }

  function origin() {
    const l = lab.getBoundingClientRect(), b = lamp.getBoundingClientRect();
    return { x: b.left + b.width / 2 - l.left, y: b.top + b.height / 2 - l.top };
  }
  function toChart(pt) {
    const l = lab.getBoundingClientRect(), c = chartBox.getBoundingClientRect();
    return { x: pt.x - (c.left - l.left), y: pt.y - (c.top - l.top) };
  }
  function toLab(pt) {
    const l = lab.getBoundingClientRect(), c = chartBox.getBoundingClientRect();
    return { x: pt.x + c.left - l.left, y: pt.y + c.top - l.top };
  }

  function typeAsk(text) {
    const el = $("lab-ask");
    if (reduce.matches) { el.textContent = text; return; }
    el.textContent = ""; let i = 0;
    clearInterval(typeAsk.timer);
    typeAsk.timer = setInterval(() => { el.textContent = text.slice(0, ++i); if (i >= text.length) clearInterval(typeAsk.timer); }, 22);
  }

  function render(key, play) {
    const def = STORIES[key];
    const head = def.head();
    $("lab-kicker").textContent = head.kicker;
    $("lab-title").textContent = head.figure;
    $("lab-text").textContent = head.text;
    $("lab-source").innerHTML = `Fuente: INE, <a href="${head.source.url}" rel="noopener">${head.source.label || "tabla " + head.source.table}</a>. Consultado con FaroINE el ${new Date(DATA.fetched).toLocaleDateString("es-ES", { day: "numeric", month: "long", year: "numeric" })}.`;
    chartBox.replaceChildren();
    st.story = def.build(chartBox.clientWidth, { origin: () => toChart(origin()), wake: () => wake() });
    st.key = key; st.hover = null;
    typeAsk(def.ask);
    if (play && !reduce.matches) { st.t0 = performance.now(); st.playing = true; }
    else { st.playing = false; st.story.frame(1); }
  }

  function select(key, focus) {
    lab.querySelectorAll('[role="tab"]').forEach((b) => {
      const on = b.dataset.story === key;
      b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1;
      if (on && focus) b.focus();
    });
    const go = () => render(key, st.started);
    if (document.startViewTransition && !reduce.matches) {
      // a quick second click skips the first transition; that rejection is expected, not an error
      const vt = document.startViewTransition(go);
      vt.ready.catch(() => {}); vt.finished.catch(() => {});
    } else go();
  }

  function target() {
    if (!st.story) return null;
    if (st.hover) return st.hover;
    if (st.playing) {
      const t = (performance.now() - st.t0) / 1000 / st.story.duration;
      if (t >= 1) { st.playing = false; queueMicrotask(applyPending); return st.story.frame(1); }
      return st.story.frame(t);
    }
    return st.story.rest();
  }

  let last = performance.now(), raf = 0;
  function tick(now) {
    raf = 0;
    const dt = clamp((now - last) / 1000, 0, 0.05); last = now;
    if (!reduce.matches) st.time += dt;
    const o = origin(), tg = target();
    let p, want;
    if (tg && tg.angle !== undefined) { // a sweep: the story gives the angle itself
      want = tg.angle; p = { x: o.x + Math.cos(want) * tg.reach, y: o.y - Math.sin(want) * tg.reach };
    } else {
      p = tg ? toLab(tg) : { x: o.x + 400, y: o.y + 200 };
      want = Math.atan2(-(p.y - o.y), p.x - o.x); // GL y goes up
    }
    if (!st.hover && !st.playing && !reduce.matches) want += Math.sin(st.time * 0.9) * 0.012;
    let diff = Math.atan2(Math.sin(want - st.angle), Math.cos(want - st.angle));
    if (reduce.matches) { st.angle = want; st.vel = 0; }
    else { // critically damped spring: the beam swings, it does not jump
      const k = 90, c = 2 * Math.sqrt(k);
      st.vel += (k * diff - c * st.vel) * dt; st.angle += st.vel * dt;
    }
    const onWanted = st.started ? 1 : 0.25;
    st.on = reduce.matches ? onWanted : st.on + (onWanted - st.on) * Math.min(1, dt * 2.5);
    if (gl) {
      gl.draw({ time: st.time, angle: st.angle, on: st.on,
        ox: o.x * st.dpr, oy: canvas.height - o.y * st.dpr, gx: p.x * st.dpr, gy: canvas.height - p.y * st.dpr });
    } else {
      lab.style.setProperty("--beam-x", o.x + "px"); lab.style.setProperty("--beam-y", o.y + "px");
      lab.style.setProperty("--beam-a", (90 - st.angle * 180 / Math.PI) + "deg");
    }
    if (st.visible && !document.hidden && (!reduce.matches || st.playing)) raf = requestAnimationFrame(tick);
  }
  const wake = () => { if (!raf) { last = performance.now(); raf = requestAnimationFrame(tick); } };

  // ---------- events ----------
  lab.querySelectorAll('[role="tab"]').forEach((b, i, all) => {
    b.addEventListener("click", () => { st.started = true; select(b.dataset.story, false); wake(); });
    b.addEventListener("keydown", (e) => {
      const n = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (n) { const nb = all[(i + n + all.length) % all.length]; st.started = true; select(nb.dataset.story, true); wake(); }
    });
  });

  const onPointer = (e) => {
    if (!st.story || st.playing || e.target.closest("input, label")) return;
    const c = chartBox.getBoundingClientRect();
    const h = st.story.hover(e.clientX - c.left, e.clientY - c.top);
    if (!h) { st.hover = null; tip.hidden = true; wake(); return; }
    st.hover = h.target;
    tip.innerHTML = h.html; tip.hidden = false;
    const p = toLab(h.target), l = lab.getBoundingClientRect();
    const half = Math.min(tip.offsetWidth / 2 + 8, l.width / 2); // keep the whole tooltip inside the panel
    tip.style.left = clamp(p.x, half, l.width - half) + "px"; tip.style.top = p.y + "px";
    wake();
  };
  chartBox.addEventListener("pointermove", onPointer);
  chartBox.addEventListener("pointerdown", onPointer);
  chartBox.addEventListener("pointerleave", () => { st.hover = null; tip.hidden = true; st.story && st.story.leave(); wake(); });

  new IntersectionObserver((entries) => {
    for (const e of entries) {
      st.visible = e.isIntersecting;
      if (e.isIntersecting && e.intersectionRatio > 0.3 && !st.started) {
        st.started = true; render(st.key, true);
      }
      if (st.visible) wake();
    }
  }, { threshold: [0, 0.3] }).observe(lab);

  let lastW = 0;
  new ResizeObserver(() => {
    resize();
    const w = chartBox.clientWidth;
    if (w && Math.abs(w - lastW) > 2) { lastW = w; render(st.key, false); }
    wake();
  }).observe(lab);
  document.addEventListener("visibilitychange", wake);
  reduceMQ.addEventListener?.("change", () => { render(st.key, false); wake(); });

  // ---------- keep the figures current ----------
  // The page carries a copy of the figures. If it is older than today (Madrid time), ask the
  // server, which refreshes them from INE once a day. On any failure the copy stays.
  let pending = null;
  // a story whose data is missing (an older copy of the figures) keeps its tab hidden
  function syncTabs() {
    lab.querySelectorAll('[role="tab"]').forEach((b) => {
      const def = STORIES[b.dataset.story];
      b.hidden = !def || (def.needs && !DATA[def.needs]);
    });
    if (STORIES[st.key].needs && !DATA[STORIES[st.key].needs]) st.key = "housing";
  }
  function applyPending() {
    if (!pending || st.playing) return;
    DATA = pending; pending = null;
    syncTabs();
    render(st.key, false);
    wake();
  }
  async function refresh() {
    const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Madrid" }).format(new Date());
    if (DATA.fetched >= today) return;
    const ctrl = new AbortController(), timer = setTimeout(() => ctrl.abort(), 30000); // a cold server needs ~15 s for its first build
    try {
      const res = await fetch(lab.dataset.api || "/api/showcase", { signal: ctrl.signal, headers: { Accept: "application/json" } });
      if (!res.ok) return;
      const fresh = await res.json();
      if (fresh && fresh.fetched > DATA.fetched && fresh.housing && fresh.pyramid) { pending = fresh; applyPending(); }
    } catch (_) { /* offline, or the page is served without the API: keep the copy */ }
    finally { clearTimeout(timer); }
  }

  if (forceMotion) lab.classList.add("lab--motion");
  resize();
  syncTabs();
  render("housing", false);
  refresh();
})();
