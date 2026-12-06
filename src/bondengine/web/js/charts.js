// Minimal, dependency-free SVG charting for the Meridian console.
// Each chart re-renders on resize (ResizeObserver) from its last config, so
// callers only ever hand over data.

const NS = "http://www.w3.org/2000/svg";
const tooltip = () => document.getElementById("tooltip");

export function niceTicks(min, max, count = 5) {
  if (!isFinite(min) || !isFinite(max)) return [];
  if (min === max) { const d = Math.abs(min) * 0.1 || 1; min -= d; max += d; }
  const span = max - min;
  const step0 = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const norm = step0 / mag;
  const step = (norm >= 7.5 ? 10 : norm >= 3.5 ? 5 : norm >= 1.5 ? 2 : 1) * mag;
  const ticks = [];
  for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-9; v += step) ticks.push(+v.toPrecision(12));
  return ticks;
}

function extent(values, pad = 0.06) {
  let lo = Infinity, hi = -Infinity;
  for (const v of values) { if (v < lo) lo = v; if (v > hi) hi = v; }
  if (!isFinite(lo)) return [0, 1];
  const d = (hi - lo) || Math.abs(hi) * 0.05 || 1;
  return [lo - d * pad, hi + d * pad];
}

function el(tag, attrs = {}, parent) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}

function pathFrom(points) {
  let d = "";
  for (let i = 0; i < points.length; i++) d += (i ? "L" : "M") + points[i][0].toFixed(2) + "," + points[i][1].toFixed(2);
  return d;
}

function showTooltip(html, clientX, clientY) {
  const t = tooltip();
  if (!t) return;
  t.innerHTML = html;
  t.classList.add("show");
  const w = t.offsetWidth, h = t.offsetHeight;
  let x = clientX + 16 + window.scrollX, y = clientY - h - 12 + window.scrollY;
  if (clientX + w + 30 > window.innerWidth) x = clientX - w - 16 + window.scrollX;
  if (clientY - h - 12 < 0) y = clientY + 18 + window.scrollY;
  t.style.left = x + "px";
  t.style.top = y + "px";
}
function hideTooltip() { tooltip()?.classList.remove("show"); }

function observe(host, render, animate = true) {
  if (!host._ro) {
    let raf = 0;
    host._ro = new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => host._render?.(false)); });
    host._ro.observe(host);
  }
  host._render = render;
  render(animate);
}

function frame(host, m) {
  const W = Math.max(host.clientWidth, 200), H = Math.max(host.clientHeight, 160);
  host.innerHTML = "";
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none" }, host);
  const defs = el("defs", {}, svg);
  return { svg, defs, W, H, iw: W - m.l - m.r, ih: H - m.t - m.b };
}

function gradient(defs, id, color, top = 0.35) {
  const g = el("linearGradient", { id, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
  el("stop", { offset: 0, "stop-color": color, "stop-opacity": top }, g);
  el("stop", { offset: 1, "stop-color": color, "stop-opacity": 0 }, g);
  return `url(#${id})`;
}

function axes(g, sx, sy, xt, yt, m, iw, ih, fx, fy, opts = {}) {
  const ax = el("g", { class: "axis" }, g);
  for (const v of yt) {
    const y = sy(v);
    el("line", { class: "gridline", x1: 0, x2: iw, y1: y, y2: y }, ax);
    const t = el("text", { x: -10, y: y + 3.5, "text-anchor": "end" }, ax);
    t.textContent = fy(v);
  }
  for (const v of xt) {
    const x = sx(v);
    if (opts.xGrid) el("line", { class: "gridline", x1: x, x2: x, y1: 0, y2: ih }, ax);
    const t = el("text", { x, y: ih + 18, "text-anchor": "middle" }, ax);
    t.textContent = fx(v);
  }
  el("line", { x1: 0, x2: iw, y1: ih, y2: ih }, ax);
  if (opts.xLabel) { const t = el("text", { class: "axis-label", x: iw, y: ih + 34, "text-anchor": "end" }, ax); t.textContent = opts.xLabel; }
  if (opts.yLabel) { const t = el("text", { class: "axis-label", x: 0, y: -12, "text-anchor": "start" }, ax); t.textContent = opts.yLabel; }
}

let uid = 0;

/**
 * Line chart.
 * cfg = { series:[{name,color,data:[{x,y}],dash,width,area,points}], xFormat, yFormat,
 *         xLabel, yLabel, markers:[{x,y,color,label}], vlines:[{x,label,color}],
 *         tooltip:(x, rows)=>html, yDomain, xDomain }
 */
export function lineChart(host, cfg) {
  const id = host._uid || (host._uid = "c" + (++uid));
  observe(host, (animate) => {
    const m = { t: 26, r: 18, b: 40, l: 56 };
    const { svg, defs, iw, ih } = frame(host, m);
    const g = el("g", { transform: `translate(${m.l},${m.t})` }, svg);
    const all = cfg.series.flatMap((s) => s.data);
    if (!all.length) return;
    const [x0, x1] = cfg.xDomain || extent(all.map((d) => d.x), 0);
    const yVals = all.map((d) => d.y).concat((cfg.markers || []).map((mk) => mk.y));
    const [y0, y1] = cfg.yDomain || extent(yVals, 0.08);
    const sx = (v) => ((v - x0) / (x1 - x0 || 1)) * iw;
    const sy = (v) => ih - ((v - y0) / (y1 - y0 || 1)) * ih;
    const fx = cfg.xFormat || ((v) => v.toFixed(2));
    const fy = cfg.yFormat || ((v) => v.toFixed(2));
    axes(g, sx, sy, niceTicks(x0, x1, 6), niceTicks(y0, y1, 5), m, iw, ih, fx, fy, cfg);

    const clip = el("clipPath", { id: id + "clip" }, defs);
    el("rect", { x: 0, y: -4, width: iw, height: ih + 8 }, clip);
    const plot = el("g", { "clip-path": `url(#${id}clip)` }, g);

    for (const vl of cfg.vlines || []) {
      const x = sx(vl.x);
      el("line", { x1: x, x2: x, y1: 0, y2: ih, stroke: vl.color || "#17140f", "stroke-width": 1.5, "stroke-dasharray": "4 4" }, plot);
      if (vl.label) { const t = el("text", { x: x + 6, y: 12, fill: "#17140f", "font-size": 10.5, "font-weight": 600, "font-family": "IBM Plex Mono, monospace" }, plot); t.textContent = vl.label; }
    }

    cfg.series.forEach((s, i) => {
      const pts = s.data.map((d) => [sx(d.x), sy(d.y)]);
      if (s.area) {
        const area = pathFrom(pts) + `L${pts[pts.length - 1][0]},${ih}L${pts[0][0]},${ih}Z`;
        el("path", { d: area, fill: gradient(defs, `${id}a${i}`, s.color, s.areaOpacity ?? 0.28) }, plot);
      }
      const p = el("path", {
        d: pathFrom(pts), class: "series" + (animate && !s.dash ? " draw" : ""),
        stroke: s.color, "stroke-width": s.width || 2.2,
        ...(s.dash ? { "stroke-dasharray": s.dash } : {}),
      }, plot);
      if (animate && !s.dash) { const len = p.getTotalLength(); p.style.setProperty("--len", len); }
      if (s.points) for (const [px, py] of pts) el("rect", { x: px - 4, y: py - 4, width: 8, height: 8, fill: s.color, stroke: "#17140f", "stroke-width": 1.5 }, plot);
    });

    for (const mk of cfg.markers || []) {
      const cx = sx(mk.x), cy = sy(mk.y);
      el("circle", { cx, cy, r: 12, fill: mk.color, opacity: 0.18 }, g);
      el("circle", { cx, cy, r: 6.5, fill: mk.color, stroke: "#17140f", "stroke-width": 2.5 }, g);
      if (mk.label) {
        const right = cx + 14 + mk.label.length * 6.8 < iw;
        const lx = right ? cx + 12 : cx - 12 - mk.label.length * 6.8 - 10;
        el("rect", { x: lx, y: cy - 27, width: mk.label.length * 6.8 + 10, height: 18, fill: "#17140f" }, g);
        const t = el("text", { x: lx + 5, y: cy - 14, fill: "#fffcf5", "font-size": 11, "font-weight": 600, "font-family": "IBM Plex Mono, monospace" }, g);
        t.textContent = mk.label;
      }
    }

    // hover layer
    const hover = el("g", { opacity: 0 }, g);
    const cross = el("line", { class: "crosshair", y1: 0, y2: ih }, hover);
    const dots = cfg.series.map((s) => el("circle", { r: 4.5, fill: s.color, class: "hover-dot" }, hover));
    const overlay = el("rect", { width: iw, height: ih, fill: "transparent" }, g);
    const base = cfg.series[0].data;
    overlay.addEventListener("mousemove", (ev) => {
      const r = overlay.getBoundingClientRect();
      const xv = x0 + ((ev.clientX - r.left) / r.width) * (x1 - x0);
      const rows = cfg.series.map((s) => nearest(s.data, xv));
      const xs = sx(rows[0].x);
      cross.setAttribute("x1", xs); cross.setAttribute("x2", xs);
      rows.forEach((d, i) => { dots[i].setAttribute("cx", sx(d.x)); dots[i].setAttribute("cy", sy(d.y)); });
      hover.setAttribute("opacity", 1);
      const html = cfg.tooltip ? cfg.tooltip(rows[0].x, rows, base) :
        `<div class="t-head">${fx(rows[0].x)}</div>` + cfg.series.map((s, i) =>
          `<div class="t-row"><span><i class="sw" style="background:${s.color}"></i>${s.name}</span><b>${fy(rows[i].y)}</b></div>`).join("");
      showTooltip(html, ev.clientX, ev.clientY);
    });
    overlay.addEventListener("mouseleave", () => { hover.setAttribute("opacity", 0); hideTooltip(); });
  }, cfg.animate !== false);
}

function nearest(data, x) {
  let lo = 0, hi = data.length - 1;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (data[mid].x < x) lo = mid; else hi = mid; }
  return Math.abs(data[lo].x - x) <= Math.abs(data[hi].x - x) ? data[lo] : data[hi];
}

/**
 * Cash-flow ladder: stacked coupon/principal bars on a time axis (years), with
 * the discount factor on a secondary axis. When principal dwarfs coupons the
 * principal bar is truncated with a break mark so coupons stay legible.
 */
export function cashflowChart(host, flows, { yieldPct, animate = true }) {
  const id = host._uid || (host._uid = "c" + (++uid));
  observe(host, (animate) => {
    const m = { t: 26, r: 52, b: 40, l: 56 };
    const { svg, defs, iw, ih } = frame(host, m);
    const g = el("g", { transform: `translate(${m.l},${m.t})` }, svg);
    if (!flows.length) return;
    const tMax = flows[flows.length - 1].years;
    const maxCoupon = Math.max(...flows.map((f) => f.coupon));
    const maxTotal = Math.max(...flows.map((f) => f.amount));
    const truncated = maxCoupon > 0 && maxTotal > maxCoupon * 3.4;
    const yTop = truncated ? maxCoupon * 2.6 : maxTotal * 1.08;
    const sx = (v) => (v / (tMax * 1.02 || 1)) * iw;
    const sy = (v) => ih - (Math.min(v, yTop) / yTop) * ih;
    const sDF = (v) => ih - v * ih;
    axes(g, sx, sy, niceTicks(0, tMax, 7), niceTicks(0, yTop, 4), m, iw, ih, (v) => v + "y", (v) => v.toFixed(v < 10 ? 2 : 0), { xLabel: "years from settlement", yLabel: "cash flow / 100" });

    // secondary axis (discount factor)
    const ax2 = el("g", { class: "axis" }, g);
    for (const v of [0, 0.25, 0.5, 0.75, 1]) { const t = el("text", { x: iw + 10, y: sDF(v) + 3.5 }, ax2); t.textContent = v.toFixed(2); }
    const lbl = el("text", { class: "axis-label", x: iw + m.r - 4, y: -12, "text-anchor": "end" }, ax2); lbl.textContent = "DF";

    const bw = Math.max(2, Math.min(22, (iw / flows.length) * 0.62));

    const bars = el("g", {}, g);
    flows.forEach((f, i) => {
      const x = sx(f.years) - bw / 2;
      const yc = sy(f.coupon);
      const delay = animate ? `${Math.min(i * 12, 600)}ms` : "0ms";
      if (f.coupon > 0) {
        const r = el("rect", { class: "bar", x, y: yc, width: bw, height: ih - yc, fill: "#1aa3d9", stroke: "#17140f", "stroke-width": bw > 5 ? 1.5 : 0 }, bars);
        if (animate) { r.style.transformOrigin = `${x}px ${ih}px`; r.animate([{ transform: "scaleY(0)" }, { transform: "scaleY(1)" }], { duration: 700, delay: parseInt(delay), easing: "cubic-bezier(.2,.8,.2,1)", fill: "backwards" }); }
      }
      if (f.principal > 0) {
        const top = sy(f.amount);
        const r = el("rect", { class: "bar", x, y: top, width: bw, height: yc - top, fill: "#f0532b", stroke: "#17140f", "stroke-width": bw > 5 ? 1.5 : 0 }, bars);
        if (animate) r.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 600, delay: 500, fill: "backwards" });
        if (truncated) {
          const by = top + 14;
          el("path", { d: `M${x - 3},${by} l${bw / 4 + 1.5},-4 l${bw / 4 + 1.5},8 l${bw / 4 + 1.5},-8 l${bw / 4 + 1.5},4`, stroke: "#fffcf5", "stroke-width": 3.5, fill: "none" }, bars);
        }
        const t = el("text", { x: x + bw / 2, y: top - 8, "text-anchor": "middle", fill: "#17140f", "font-size": 11, "font-weight": 600, "font-family": "IBM Plex Mono, monospace" }, bars);
        t.textContent = f.amount.toFixed(2);
      }
    });

    // discount-factor curve
    const dfPts = [[sx(0), sDF(1)], ...flows.map((f) => [sx(f.years), sDF(f.present_value / f.amount || 0)])];
    const p = el("path", { d: pathFrom(dfPts), class: "series" + (animate ? " draw" : ""), stroke: "#5b2a86", "stroke-width": 2.4 }, g);
    if (animate) p.style.setProperty("--len", p.getTotalLength());

    // hover
    const hoverLine = el("line", { class: "crosshair", y1: 0, y2: ih, opacity: 0 }, g);
    const overlay = el("rect", { width: iw, height: ih, fill: "transparent" }, g);
    overlay.addEventListener("mousemove", (ev) => {
      const r = overlay.getBoundingClientRect();
      const tv = ((ev.clientX - r.left) / r.width) * tMax * 1.02;
      const f = nearest(flows.map((d) => ({ ...d, x: d.years })), tv);
      hoverLine.setAttribute("x1", sx(f.years)); hoverLine.setAttribute("x2", sx(f.years)); hoverLine.setAttribute("opacity", 1);
      showTooltip(
        `<div class="t-head">${f.payment_date}${f.payment_date !== f.coupon_date ? ` <span style="color:#cfc6b6">(acc. ${f.coupon_date})</span>` : ""}</div>
         <div class="t-row"><span><i class="sw" style="background:#1aa3d9"></i>Coupon</span><b>${f.coupon.toFixed(6)}</b></div>
         ${f.principal ? `<div class="t-row"><span><i class="sw" style="background:#f0532b"></i>Principal</span><b>${f.principal.toFixed(4)}</b></div>` : ""}
         <div class="t-row"><span><i class="sw" style="background:#5b2a86"></i>PV @ ${yieldPct.toFixed(3)}%</span><b>${f.present_value.toFixed(6)}</b></div>
         <div class="t-row"><span>Periods (tₖ)</span><b>${f.periods.toFixed(4)}</b></div>`,
        ev.clientX, ev.clientY);
    });
    overlay.addEventListener("mouseleave", () => { hoverLine.setAttribute("opacity", 0); hideTooltip(); });
  }, animate);
}
