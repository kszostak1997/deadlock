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

// One site: matches and reports, the Performance page, and the aim sessions.
const NAV = [["matches", "/", "Matches"], ["performance", "/performance.html", "Performance"],
             ["aim", "/aim.html", "Aim sessions"]];

export async function header(active) {
  const el = document.querySelector("header");
  let st = null, err = "";
  try { st = await api("/api/state"); } catch (e) { err = e.message; }
  const links = st?.links || {};
  const sib = [["Top Matches", links.top_matches]].filter(([, u]) => u);
  const a = st?.agent;
  const on = a && Date.now() / 1000 - a.last_seen < 180;
  el.innerHTML = `<a class="brand" href="/" style="text-decoration:none"><strong>Deadlock Coach</strong></a>
    <nav>${NAV.map(([k, href, label]) =>
      `<a href="${href}" class="${k === active ? "on" : ""}">${label}</a>`).join("")}</nav>
    <span class="status">${err ? "API error: " + esc(err) : `<span class="dot ${on ? "on" : ""}"></span>PC ${on ? "online" : "offline"}` +
      (a ? ` · seen ${ago(a.last_seen)}` : "") + (a && a.recording ? " · recording aim" : "") +
      (st.queued ? ` · ${st.queued} match(es) waiting` : "")}</span>
    ${sib.map(([label, u]) => `<a class="sibling" href="${esc(u)}">${label} ↗</a>`).join("")}`;
  return st;
}

export const PLOT_LAYOUT = (title, extra) => Object.assign({ title, paper_bgcolor: "#1c1f25",
  plot_bgcolor: "#1c1f25", font: { color: "#e6e6e6" }, margin: { t: 40, r: 20, b: 40, l: 50 } }, extra || {});
export const PLOT_CFG = { displayModeBar: false, responsive: true };

// Aim pieces shared by the aim report and the match report.
const KIND = { sensitivity: "Sensitivity", technique: "Technique", setup: "Setup",
               physical: "Physical", training: "Training" };
export function aimRecs(recs) {
  if (!recs || !recs.length) return `<p class="muted">Nothing to change from this session.</p>`;
  return `<ul>${recs.map((r) => `<li><strong>${esc(KIND[r.kind] || r.kind)}${r.change_pct != null
    ? ` ${r.change_pct > 0 ? "+" : ""}${r.change_pct}%` : ""}</strong>
    ${r.confidence ? `<span class="muted">(${esc(r.confidence)} confidence)</span>` : ""}: ${esc(r.why)}</li>`).join("")}</ul>`;
}

export function aimDirections(dirs) {
  if (!dirs || !dirs.some((d) => d.flicks)) return "";
  const f = (v, d = 2) => v == null ? "–" : Number(v).toFixed(d);
  return `<table><thead><tr><th>Direction</th><th>Flicks</th><th>Gain</th><th>Long-flick gain</th>
    <th>Cut short</th><th>Reach (p95)</th></tr></thead><tbody>${dirs.map((d) => `<tr>
    <td>${esc(d.direction)}</td><td>${d.flicks}</td><td>${f(d.gain)}</td><td>${f(d.gain_large)}</td>
    <td class="${d.cut_short_pct > 25 ? "loss" : ""}">${d.cut_short_pct == null ? "–" : Math.round(d.cut_short_pct) + "%"}</td>
    <td>${d.reach_cm == null ? "–" : f(d.reach_cm, 1) + " cm"}</td></tr>`).join("")}</tbody></table>
    <p class="muted">Gain 1.00 = the flick landed where you stopped; below 1 = stopped short. "Cut short"
    = stopped early and pushed on the same way. One side much worse than the other is usually
    physical (arm room, pad edge, grip), not sensitivity.</p>`;
}
