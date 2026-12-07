// Shared helpers for the pages. No build step: plain ES modules.
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
  return data;
}

export const qs = (k) => new URLSearchParams(location.search).get(k);
export const fmtTime = (ts) => ts ? new Date(ts * 1000).toLocaleString([], {
  year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
export const fmtDur = (s) => s ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "";
export function ago(ts) {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

// Python-style "{:.1f}" / "{:+.0f}" formats from the metric catalog.
export function pyfmt(f, v) {
  const m = /\{:(\+)?\.(\d)f\}/.exec(f || "{:.2f}");
  const s = Number(v).toFixed(m ? Number(m[2]) : 2);
  return m && m[1] && v >= 0 ? `+${s}` : s;
}

let catalogP = null;
export const catalog = () => (catalogP ||= api("/api/catalog"));

export function fmtMetric(meta, v) {
  if (v === null || v === undefined) return "–";
  return pyfmt(meta?.fmt, v) + (meta?.unit === "%" ? "%" : "");
}

export function hero(cat, id) {
  if (!id) return "?";
  return (cat.heroes || {})[id] || `Hero ${id}`;
}

export const STATUS = {
  queued: "Waiting for your PC", pending: "Waiting for match data",
  metadata: "Quick report · replay pending", downloading: "Downloading replay",
  downloaded: "Parsing replay", parsed: "Analysing", analyzed: "Analysed",
  metadata_only: "Quick report only", error: "Error",
};

// Each site (deadlock-analyzer = ReplayCoach, deadlock-aim = AimCoach) says who it is and
// where its siblings live in /api/state.
const NAV = {
  analyzer: { brand: "ReplayCoach", links: [["matches", "/", "Matches"], ["trends", "/trends.html", "Trends"]] },
  aim: { brand: "AimCoach", links: [["sessions", "/", "Sessions"]] },
};

export async function header(active) {
  const el = document.querySelector("header");
  let st = null, err = "";
  try { st = await api("/api/state"); } catch (e) { err = e.message; }
  const nav = NAV[st?.site] || NAV.analyzer;
  const links = st?.links || {};
  const sib = [st?.site === "aim" ? ["ReplayCoach", links.analyzer] : ["AimCoach", links.aim],
               ["Top Matches", links.top_matches]].filter(([, u]) => u);
  const a = st?.agent;
  const on = a && Date.now() / 1000 - a.last_seen < 180;
  el.innerHTML = `<a class="brand" href="/" style="text-decoration:none"><strong>${nav.brand}</strong></a>
    <nav>${nav.links.map(([k, href, label]) =>
      `<a href="${href}" class="${k === active ? "on" : ""}">${label}</a>`).join("")}</nav>
    <span class="status">${err ? "API error: " + esc(err) : `<span class="dot ${on ? "on" : ""}"></span>PC ${on ? "online" : "offline"}` +
      (a ? ` · seen ${ago(a.last_seen)}` : "") + (st.queued ? ` · ${st.queued} match(es) waiting` : "")}</span>
    ${sib.map(([label, u]) => `<a class="sibling" href="${esc(u)}">${label} ↗</a>`).join("")}`;
  return st;
}

export const PLOT_LAYOUT = (title, extra) => Object.assign({ title, paper_bgcolor: "#1c1f25",
  plot_bgcolor: "#1c1f25", font: { color: "#e6e6e6" }, margin: { t: 40, r: 20, b: 40, l: 50 } }, extra || {});
export const PLOT_CFG = { displayModeBar: false, responsive: true };
