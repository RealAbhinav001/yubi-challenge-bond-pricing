// Thin typed-ish client for the Meridian JSON API. Every call reports its
// round-trip latency so the console can surface it.

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

const listeners = new Set();
export const onLatency = (fn) => listeners.add(fn);

async function call(method, path, body, { signal } = {}) {
  const t0 = performance.now();
  const res = await fetch(path, {
    method,
    signal,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const ms = performance.now() - t0;
  const timing = res.headers.get("Server-Timing");
  const serverMs = timing ? parseFloat(timing.split("dur=")[1]) : NaN;
  listeners.forEach((fn) => fn({ path, ms, serverMs }));
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    let msg = data?.detail ?? res.statusText;
    if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join(" · ");
    throw new ApiError(msg, res.status);
  }
  return data;
}

export const api = {
  health: () => call("GET", "/api/health"),
  meta: () => call("GET", "/api/meta"),
  portfolio: () => call("GET", "/api/portfolio"),
  analyze: (req, opts) => call("POST", "/api/analyze", req, opts),
  curve: (req) => call("POST", "/api/curve", req),
  demand: (req, opts) => call("POST", "/api/demand", req, opts),
  benchmark: (n) => call("GET", `/api/benchmark?bonds=${n}`),
};
