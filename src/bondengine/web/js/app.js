// Meridian console controller.
import { api, onLatency } from "./api.js";
import { cashflowChart, lineChart } from "./charts.js";

const $ = (id) => document.getElementById(id);
const fmt = (v, d = 4) => (v === null || v === undefined || !isFinite(v) ? "—" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
const fmtInt = (v) => (isFinite(v) ? Math.round(v).toLocaleString("en-US") : "—");
const fmtRate = (v) => (v >= 1e6 ? (v / 1e6).toFixed(2) + "M" : v >= 1e3 ? (v / 1e3).toFixed(1) + "k" : v.toFixed(0));
const sym = { INR: "₹", USD: "$", EUR: "€", GBP: "£" };
const C = {
  ink: "#17140f", cobalt: "#2340e8", tomato: "#f0532b", saffron: "#f6b400", jade: "#0c9b6a",
  orchid: "#b43fb5", sky: "#1aa3d9", plum: "#5b2a86", rose: "#e8467c", teal: "#0b8a8f",
};
const ROW_COLORS = [C.cobalt, C.tomato, C.saffron, C.jade, C.orchid, C.sky, C.plum, C.rose, C.teal];

const state = {
  meta: null,
  book: null,
  curveReq: null,
  curve: null,
  estimate: null,
  quoteMode: "yield",
  activeId: null,
  last: null,
  inflight: null,
  queued: false,
  demandInflight: null,
};

/* ------------------------------------------------------------------ helpers */
function tween(node, to, digits, suffix = "", ms = 520) {
  if (!node) return;
  const from = parseFloat(node.dataset.v ?? "NaN");
  node.dataset.v = to;
  if (!isFinite(to)) { node.textContent = "—"; return; }
  if (!isFinite(from) || from === to) { node.textContent = fmt(to, digits) + suffix; return; }
  const t0 = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - t0) / ms);
    const e = 1 - Math.pow(1 - k, 4);
    node.textContent = fmt(from + (to - from) * e, digits) + suffix;
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function setFill(range) {
  const min = +range.min, max = +range.max, v = +range.value;
  range.style.setProperty("--fill", `${((v - min) / (max - min)) * 100}%`);
}

function showError(msg) {
  const b = $("form-error");
  b.textContent = msg;
  b.classList.toggle("show", Boolean(msg));
}

/* ------------------------------------------------------------- term sheet */
const fields = {
  id: "f-id", coupon_pct: "f-coupon", issue_date: "f-issue", maturity_date: "f-maturity", frequency: "f-freq",
  day_count: "f-dc", business_day_convention: "f-bdc", face: "f-face", redemption: "f-redemption",
};

function loadBond(row) {
  state.activeId = row.id;
  const b = row.bond;
  $("f-id").value = b.id;
  $("f-coupon").value = +b.coupon_pct.toFixed(6);
  $("f-issue").value = b.issue_date;
  $("f-maturity").value = b.maturity_date;
  $("f-freq").value = String(b.frequency);
  $("f-dc").value = b.day_count;
  $("f-bdc").value = b.business_day_convention;
  $("f-face").value = b.face;
  $("f-redemption").value = b.redemption;
  $("f-settle").value = state.book.settlement;
  setQuoteMode(row.quote_type === "price" ? "price" : "yield", false);
  $("f-quote").value = row.quote_type === "price" ? row.quote : +row.quote.toFixed(6);
  $("preset").value = row.id;
  document.querySelectorAll("#book tbody tr").forEach((tr) => tr.classList.toggle("active", tr.dataset.id === row.id));
  $("qb-ccy").textContent = " " + (b.currency || "");
  runAnalyze({ animate: true });
}

function readRequest() {
  const bond = {};
  for (const [k, id] of Object.entries(fields)) bond[k] = $(id).value;
  bond.coupon_pct = parseFloat(bond.coupon_pct);
  bond.frequency = parseInt(bond.frequency, 10);
  bond.face = parseFloat(bond.face);
  bond.redemption = parseFloat(bond.redemption);
  const ccy = state.book?.rows.find((r) => r.id === state.activeId)?.bond?.currency;
  if (ccy) bond.currency = ccy;
  return {
    bond,
    settlement: $("f-settle").value,
    quote_type: state.quoteMode,
    quote: parseFloat($("f-quote").value),
    curve: state.curveReq,
    scenario_range_bps: 300,
  };
}

function setQuoteMode(mode, rerun = true) {
  if (mode === state.quoteMode && rerun) return;
  const prev = state.last;
  state.quoteMode = mode;
  const seg = $("quote-toggle");
  seg.classList.toggle("right", mode === "price");
  seg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.q === mode));
  if (rerun && prev) {
    // Convert the current quote so the instrument does not jump.
    $("f-quote").value = mode === "price" ? prev.clean_price.toFixed(6) : prev.yield_pct.toFixed(6);
    runAnalyze({ animate: false });
  }
}

/* --------------------------------------------------------------- analysis */
async function runAnalyze({ animate = false } = {}) {
  if (state.inflight) { state.queued = { animate }; return; }
  const req = readRequest();
  document.querySelectorAll(".input").forEach((i) => i.classList.remove("invalid"));
  if (!isFinite(req.quote)) { $("f-quote").classList.add("invalid"); return; }
  state.inflight = true;
  try {
    const res = await api.analyze(req);
    state.last = res;
    showError("");
    render(res, animate);
    runDemand(animate);
  } catch (err) {
    showError(err.message);
    if (/settlement/i.test(err.message)) $("f-settle").classList.add("invalid");
    if (/maturity/i.test(err.message)) $("f-maturity").classList.add("invalid");
    if (/price|yield/i.test(err.message)) $("f-quote").classList.add("invalid");
  } finally {
    state.inflight = null;
    if (state.queued) { const q = state.queued; state.queued = false; runAnalyze(q); }
  }
}

function render(a, animate) {
  const ccy = a.bond.currency;
  $("qb-id").textContent = `${a.bond.id} · ${a.bond.day_count} · ${a.bond.business_day_convention}`;
  tween($("qb-price"), a.clean_price, 4);
  tween($("qb-yield"), a.yield_pct, 4, "%");
  tween($("qb-dirty"), a.dirty_price, 4);
  tween($("qb-accrued"), a.accrued_interest, 4);
  const z = $("qb-z");
  if (a.z_spread_bps !== undefined) { tween(z, a.z_spread_bps, 1, " bp"); z.className = "v " + (a.z_spread_bps >= 0 ? "down" : "up"); }
  tween($("qb-fair"), a.curve_clean_price, 4);
  $("qb-amount").textContent = (sym[ccy] || "") + fmtInt(a.settlement_amount);

  // scrubber follows the solved yield
  const scrub = $("scrub");
  if (document.activeElement !== scrub) scrub.value = a.yield_pct;
  setFill(scrub);
  $("scrub-val").textContent = a.yield_pct.toFixed(3) + "%";

  $("stub-tag").textContent = a.bond.coupon_pct === 0 ? "zero coupon" : a.bond.front_stub ? "short front stub" : "regular schedule";

  renderKpis(a);
  renderPriceYield(a, animate);
  cashflowChart($("chart-cf"), a.cashflows, { yieldPct: a.yield_pct, animate });
  $("ro-flows").textContent = a.cashflows.length;
  $("ro-next").textContent = a.cashflows[0]?.payment_date ?? "—";
  $("ro-days").textContent = a.accrued_days;
  renderCurve(animate);
}

function renderKpis(a) {
  const k = [
    ["Modified duration", a.modified_duration, 4, "years", C.cobalt, "#fff"],
    ["Macaulay duration", a.macaulay_duration, 4, "years", C.sky, "#fff"],
    ["Convexity", a.convexity, 3, "years²", C.saffron, C.ink],
    ["DV01 / 100", a.dv01, 5, "price per 1bp", C.tomato, "#fff"],
    ["DV01 position", a.dv01_position, 0, `${a.bond.currency} per 1bp`, C.jade, "#fff"],
    ["Yield elasticity", a.yield_elasticity, 4, "%ΔP / %Δy", C.orchid, "#fff"],
    ["Accrued interest", a.accrued_interest, 6, `${a.accrued_days} days`, "#fffcf5", C.ink],
    ["Settlement amount", a.settlement_amount, 0, `${a.bond.currency} for face`, C.plum, "#fff"],
  ];
  const host = $("kpis");
  if (!host.children.length) {
    host.innerHTML = k.map(([label], i) =>
      `<div class="kpi" style="--accent:${k[i][4]};--on:${k[i][5]}"><div class="k">${label}</div><div class="v" id="kpi-${i}">—</div><div class="h" id="kpih-${i}"></div></div>`).join("");
  }
  k.forEach(([, v, d, hint], i) => { tween($("kpi-" + i), v, d); $("kpih-" + i).textContent = hint; });
}

function renderPriceYield(a, animate) {
  const sc = a.scenario;
  lineChart($("chart-py"), {
    animate,
    xLabel: "yield %",
    yLabel: "clean price",
    xFormat: (v) => v.toFixed(2) + "%",
    yFormat: (v) => v.toFixed(2),
    series: [
      { name: "Exact", color: C.cobalt, width: 3, area: true, areaOpacity: 0.14, data: sc.map((p) => ({ x: p.yield_pct, y: p.price, shock: p.shock_bps })) },
      { name: "Duration", color: C.tomato, dash: "6 5", width: 2, data: sc.map((p) => ({ x: p.yield_pct, y: p.duration_approx })) },
      { name: "+ Convexity", color: C.jade, dash: "2 4", width: 2.2, data: sc.map((p) => ({ x: p.yield_pct, y: p.convexity_approx })) },
    ],
    markers: [{ x: a.yield_pct, y: a.clean_price, color: C.saffron, label: `${a.clean_price.toFixed(3)} @ ${a.yield_pct.toFixed(3)}%` }],
    tooltip: (x, rows) => {
      const shock = rows[0].shock ?? 0;
      const err1 = rows[1].y - rows[0].y, err2 = rows[2].y - rows[0].y;
      return `<div class="t-head">${x.toFixed(3)}% · ${shock >= 0 ? "+" : ""}${shock.toFixed(0)} bp</div>
        <div class="t-row"><span><i class="sw" style="background:${C.cobalt}"></i>Exact</span><b>${rows[0].y.toFixed(4)}</b></div>
        <div class="t-row"><span><i class="sw" style="background:${C.tomato}"></i>Duration err</span><b>${err1.toFixed(4)}</b></div>
        <div class="t-row"><span><i class="sw" style="background:${C.jade}"></i>+Convexity err</span><b>${err2.toFixed(4)}</b></div>`;
    },
  });
}

/* ------------------------------------------------------------------ curve */
async function loadCurve() {
  state.curve = await api.curve(state.curveReq);
}

function renderCurve(animate) {
  if (!state.curve) return;
  const c = state.curve;
  const a = state.last;
  const markers = [];
  if (a && a.cashflows.length) {
    const t = a.cashflows[a.cashflows.length - 1].years / 1; // periods/f already in years
    markers.push({ x: t, y: a.yield_pct, color: C.tomato, label: a.bond.id });
  }
  lineChart($("chart-curve"), {
    animate: animate && !state.curveDrawn,
    xLabel: "tenor (years)",
    yLabel: "rate %",
    xFormat: (v) => v + "y",
    yFormat: (v) => v.toFixed(2),
    series: [
      { name: "Zero", color: C.jade, width: 3, area: true, areaOpacity: 0.16, data: c.grid.map((g) => ({ x: g.t, y: g.zero_pct })) },
      { name: "Forward", color: C.orchid, width: 1.8, data: c.grid.map((g) => ({ x: g.t, y: g.forward_pct })) },
      { name: "Par", color: C.saffron, width: 2, points: true, data: c.par.map((p) => ({ x: p.t, y: p.par_pct })) },
    ],
    markers,
    tooltip: (x, rows) => `<div class="t-head">${x.toFixed(2)}y</div>
      <div class="t-row"><span><i class="sw" style="background:${C.jade}"></i>Zero</span><b>${rows[0].y.toFixed(4)}%</b></div>
      <div class="t-row"><span><i class="sw" style="background:${C.orchid}"></i>Forward</span><b>${rows[1].y.toFixed(4)}%</b></div>
      <div class="t-row"><span><i class="sw" style="background:${C.saffron}"></i>Par (nearest)</span><b>${rows[2].y.toFixed(3)}%</b></div>`,
  });
  state.curveDrawn = true;
}

/* ------------------------------------------------------------- elasticity */
async function runDemand(animate = false) {
  const a = state.last, est = state.estimate;
  if (!a || !est) return;
  if (state.demandInflight) { state.demandQueued = true; return; }
  state.demandInflight = true;
  const eps = parseFloat($("eps").value);
  try {
    const res = await api.demand({
      bond: readRequest().bond,
      settlement: a.settlement,
      reference_price: a.clean_price,
      reference_quantity: est.reference_quantity,
      elasticity: eps,
      max_multiple: 3,
      points: 90,
      highlight_multiple: parseFloat($("size").value),
    });
    const pts = res.points;
    const near = res.highlight;
    lineChart($("chart-demand"), {
      animate,
      xLabel: "issue size (units)",
      yLabel: "clearing price",
      xFormat: (v) => fmtRate(v),
      yFormat: (v) => v.toFixed(2),
      series: [{ name: "Clearing price", color: C.orchid, width: 3, area: true, areaOpacity: 0.16, data: pts.map((p) => ({ x: p.quantity, y: p.price, p })) }],
      vlines: [{ x: est.reference_quantity, label: "reference", color: C.ink }],
      markers: [{ x: near.quantity, y: near.price, color: C.sky, label: `${fmtRate(near.quantity)} @ ${near.price.toFixed(3)}` }],
      tooltip: (_x, rows) => {
        const p = rows[0].p;
        return `<div class="t-head">size ${fmtInt(p.quantity)}</div>
          <div class="t-row"><span>Clearing price</span><b>${p.price.toFixed(4)}</b></div>
          <div class="t-row"><span>Clearing yield</span><b>${p.yield_pct.toFixed(4)}%</b></div>
          <div class="t-row"><span>Concession</span><b>${p.concession_bps >= 0 ? "+" : ""}${p.concession_bps.toFixed(2)} bp</b></div>`;
      },
    });
    $("ro-cp").textContent = near.price.toFixed(4);
    $("ro-cy").textContent = near.yield_pct.toFixed(3) + "%";
    const conc = $("ro-conc");
    conc.textContent = (near.concession_bps >= 0 ? "+" : "") + near.concession_bps.toFixed(2) + " bp";
    conc.className = "v " + (near.concession_bps > 0.005 ? "pos" : near.concession_bps < -0.005 ? "neg" : "");
  } catch (err) {
    showError(err.message);
  } finally {
    state.demandInflight = null;
    if (state.demandQueued) { state.demandQueued = false; runDemand(false); }
  }
}

/* -------------------------------------------------------------- portfolio */
function renderBook(book) {
  const rows = book.rows.filter((r) => !r.error);
  const maxDur = Math.max(...rows.map((r) => r.modified_duration));
  const freq = { 1: "A", 2: "S", 4: "Q", 12: "M" };
  const dcIndex = (dc) => Math.max(0, (state.meta?.day_counts || []).indexOf(dc));
  $("book").querySelector("tbody").innerHTML = book.rows.map((r, idx) => {
    const color = ROW_COLORS[idx % ROW_COLORS.length];
    if (r.error) return `<tr data-id="${r.id}"><td>${r.id}</td><td colspan="11" style="color:#ff5c8a;text-align:left">${r.error}</td></tr>`;
    const z = r.z_spread_bps;
    return `<tr data-id="${r.id}">
      <td><span class="id-swatch" style="background:${color}"></span>${r.id}</td>
      <td><span class="tag dc dc-${dcIndex(r.bond.day_count)}">${r.bond.day_count}</span></td>
      <td>${freq[r.bond.frequency]}</td>
      <td>${r.bond.maturity_date}</td>
      <td>${r.yield_pct.toFixed(4)}</td>
      <td>${r.clean_price.toFixed(4)}</td>
      <td>${r.accrued_interest.toFixed(4)}</td>
      <td>${r.dirty_price.toFixed(4)}</td>
      <td><div class="bar-cell">${r.modified_duration.toFixed(3)}<span class="mini-bar"><i style="width:${(r.modified_duration / maxDur) * 100}%;background:${color}"></i></span></div></td>
      <td>${r.convexity.toFixed(2)}</td>
      <td>${r.dv01.toFixed(5)}</td>
      <td class="${z >= 0 ? "spread-pos" : "spread-neg"}">${z >= 0 ? "+" : ""}${z.toFixed(1)} bp</td>
    </tr>`;
  }).join("");
  $("book").querySelectorAll("tbody tr").forEach((tr) => tr.addEventListener("click", () => {
    const row = book.rows.find((r) => r.id === tr.dataset.id);
    if (row && !row.error) { loadBond(row); window.scrollTo({ top: 0, behavior: "smooth" }); }
  }));
  $("book-tag").textContent = `${rows.length}/${book.rows.length} priced · settle ${book.settlement}`;
}

function renderTicker(book) {
  const items = book.rows.filter((r) => !r.error).map((r, i) => {
    const prem = r.clean_price - 100;
    const cls = prem >= 0 ? "up" : "dn";
    const arrow = prem >= 0 ? "▲" : "▼";
    return `<span class="ticker-item"><span class="sq" style="background:${ROW_COLORS[i % ROW_COLORS.length]}"></span>
      <b>${r.id}</b> ${r.yield_pct.toFixed(3)}% <span class="${cls}">${arrow} ${r.clean_price.toFixed(3)}</span>
      <span style="color:#a39a8b">D ${r.modified_duration.toFixed(2)}</span></span>`;
  }).join("");
  $("ticker").innerHTML = items + items; // duplicated for a seamless loop
}

/* -------------------------------------------------------------- benchmark */
async function runBench() {
  const btn = $("bench-run");
  btn.disabled = true; btn.classList.add("loading"); btn.querySelector(".lbl").textContent = "Running…";
  try {
    const r = await api.benchmark($("bench-n").value);
    const vals = {
      price: r.batch_price_throughput_per_s, risk: r.batch_risk_throughput_per_s,
      solve: r.batch_yield_solve_throughput_per_s, scalar: r.scalar_throughput_per_s,
    };
    const top = Math.log10(Math.max(...Object.values(vals)) * 1.15);
    const lo = 2; // log-scale floor at 100/s
    for (const [k, v] of Object.entries(vals)) {
      $("b-" + k).textContent = fmtRate(v) + " bonds/s";
      $("bf-" + k).style.width = `${Math.max(3, ((Math.log10(v) - lo) / (top - lo)) * 100)}%`;
    }
    tween($("b-speedup"), r.speedup_vs_scalar, 0, "×", 900);
    $("b-p50").textContent = r.scalar_p50_us.toFixed(0) + " µs";
    $("b-p99").textContent = r.scalar_p99_us.toFixed(0) + " µs";
    $("b-parity").textContent = r.parity_max_abs_diff.toExponential(1);
    $("b-rt").textContent = r.yield_roundtrip_max_abs_diff_bp.toExponential(1) + " bp";
  } catch (err) {
    showError("Benchmark: " + err.message);
  } finally {
    btn.disabled = false; btn.classList.remove("loading"); btn.querySelector(".lbl").textContent = "Run again";
  }
}

/* ------------------------------------------------------------------- init */
function wire() {
  let debounce;
  const schedule = () => { clearTimeout(debounce); debounce = setTimeout(() => runAnalyze({ animate: false }), 220); };
  document.querySelectorAll("#term-form .input:not(#preset)").forEach((i) => i.addEventListener("input", schedule));
  $("preset").addEventListener("change", (e) => {
    const row = state.book.rows.find((r) => r.id === e.target.value);
    if (row) loadBond(row);
  });
  $("quote-toggle").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => setQuoteMode(b.dataset.q)));

  const scrub = $("scrub");
  scrub.addEventListener("input", () => {
    setFill(scrub);
    $("scrub-val").textContent = (+scrub.value).toFixed(3) + "%";
    if (state.quoteMode !== "yield") setQuoteMode("yield", false);
    $("f-quote").value = (+scrub.value).toFixed(4);
    runAnalyze({ animate: false });
  });

  for (const id of ["size", "eps"]) {
    const r = $(id);
    r.addEventListener("input", () => {
      setFill(r);
      $("size-val").textContent = (+$("size").value).toFixed(2) + "×";
      $("eps-val").textContent = (+$("eps").value).toFixed(1);
      runDemand(false);
    });
  }
  $("bench-run").addEventListener("click", runBench);

  document.addEventListener("keydown", (e) => {
    if (!state.last || ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const y = state.last.yield_pct + (e.key === "ArrowRight" ? 0.01 : -0.01) * (e.shiftKey ? 10 : 1);
    setQuoteMode("yield", false);
    $("f-quote").value = y.toFixed(4);
    runAnalyze({ animate: false });
  });
}

async function init() {
  onLatency(({ ms, serverMs }) => {
    $("api-latency").textContent = isFinite(serverMs) ? `${serverMs.toFixed(1)} ms` : `${ms.toFixed(0)} ms`;
  });
  wire();
  try {
    const [meta, book] = await Promise.all([api.meta(), api.portfolio()]);
    state.meta = meta; state.book = book;
    $("api-dot").classList.add("live");
    $("api-status").textContent = "● Engine online";
    $("api-version").textContent = "v" + meta.version;
    $("settle-pill").textContent = book.settlement;
    $("f-dc").innerHTML = meta.day_counts.map((d) => `<option>${d}</option>`).join("");
    $("f-bdc").innerHTML = meta.business_day_conventions.map((d) => `<option>${d}</option>`).join("");
    $("preset").innerHTML = book.rows.filter((r) => !r.error).map((r) => `<option value="${r.id}">${r.id}</option>`).join("");

    state.curveReq = { tenors: book.curve.tenors, par_yields_pct: book.curve.par_yields_pct, frequency: 2 };
    state.estimate = book.demand;
    const eps = $("eps");
    eps.value = book.demand.elasticity.toFixed(1);
    $("eps-val").textContent = (+eps.value).toFixed(1);
    $("eps-tag").textContent = `ε̂ = ${book.demand.elasticity.toFixed(2)} ± ${book.demand.standard_error.toFixed(2)} · R² ${book.demand.r_squared.toFixed(3)}`;
    setFill(eps); setFill($("size"));

    renderBook(book);
    renderTicker(book);
    await loadCurve();
    const first = book.rows.find((r) => !r.error);
    if (first) loadBond(first);
  } catch (err) {
    $("api-dot").classList.add("err");
    $("api-status").textContent = "● Engine offline";
    showError("Could not reach the pricing API: " + err.message);
  }
}

init();
