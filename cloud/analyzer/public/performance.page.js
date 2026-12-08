// Performance: Aiming skill (from the aim sessions) and In-game performance (from analysed
// matches). Both halves are computed on the PC (deadlockweb/performance.py) and pushed here.
import { api, catalog, esc, fmtMetric, header, PLOT_CFG, PLOT_LAYOUT, qs } from "./app.js";

const main = document.getElementById("main");
const [st, cat] = await Promise.all([header("performance"), catalog()]);
const players = st ? st.players : [];
const player = Number(qs("player")) || (players[0] && players[0].account_id);
const metric = qs("metric") || "souls_per_min";
const METRICS = Object.fromEntries((cat.replay_metrics || []).map((x) => [x.id, x]));
const CATS = cat.replay_categories || {};
const data = await api(`/api/performance?player=${player || 0}`);
const aim = data.aim, game = data.game;

const pyf = (f, v) => {
  if (v == null) return "–";
  const m = /\{:(\+)?\.(\d)f\}/.exec(f || "{:.2f}");
  const s = Number(v).toFixed(m ? Number(m[2]) : 2);
  return m && m[1] && v >= 0 ? `+${s}` : s;
};
const ARROW = { improved: ["▲", "win", "better"], declined: ["▼", "loss", "worse"],
                steady: ["＝", "muted", "steady"], new: ["·", "muted", "new"] };
const trendCell = (t) => { const [a, c, w] = ARROW[t] || ARROW.new; return `<td class="${c}">${a} ${w}</td>`; };
const VERDICT = { progressing: "win", regressing: "loss" };
const verdict = (x) => `<p class="verdict ${VERDICT[x.verdict] || "muted"}"><strong>${esc(x.verdict_text || "")}</strong></p>`;
const suggestions = (list) => list && list.length ? `<div class="tools">${list.map((s) => `<div class="tool">
  <strong>${esc(s.title)}</strong><p>${esc(s.text)}</p></div>`).join("")}</div>` : "";

// ---- Aiming skill -----------------------------------------------------------------------------
let aimHtml = `<section id="aiming"><h2>Aiming skill</h2>`;
if (!aim || aim.verdict === "none") {
  aimHtml += `<p class="muted">${esc(aim ? aim.verdict_text : "No aim data yet. Start aim tracking in the desktop app and play a match.")}</p>`;
} else {
  aimHtml += verdict(aim) + `<p class="muted">Last ${aim.recent_sessions} session(s) against the
    ${aim.previous_sessions} before${aim.dpi ? ` · ${aim.dpi} DPI` : ""}${aim.sensitivity ? ` · sensitivity ${aim.sensitivity}` : ""}${aim.cm_per_360 ? ` · ${aim.cm_per_360.toFixed(1)} cm/360°` : ""}.
    <a href="/aim.html">All aim sessions</a></p>
  <table><thead><tr><th>Stat</th><th>Before</th><th>Recent</th><th>Change</th></tr></thead><tbody>
  ${aim.stats.map((s) => `<tr><td>${esc(s.label)}</td><td>${pyf(s.fmt, s.previous)}${s.previous != null ? esc(s.unit) : ""}</td>
    <td><strong>${pyf(s.fmt, s.recent)}${s.recent != null ? esc(s.unit) : ""}</strong></td>${trendCell(s.trend)}</tr>`).join("")}
  </tbody></table>
  <h3>What the data says</h3><ul>${aim.feedback.map((f) => `<li>${esc(f)}</li>`).join("") || `<li class="muted">Nothing stands out yet.</li>`}</ul>
  <h3>What to do</h3>${suggestions(aim.suggestions)}
  <div id="ch-aim" class="chart" style="height:320px"></div>`;
}
aimHtml += `</section>`;

// ---- In-game performance ----------------------------------------------------------------------
const opts = Object.entries(CATS).map(([k, label]) => `<optgroup label="${esc(label)}">${
  (cat.replay_metrics || []).filter((x) => x.category === k).map((x) =>
    `<option value="${x.id}" ${x.id === metric ? "selected" : ""}>${esc(x.label)}</option>`).join("")}</optgroup>`).join("");
let gameHtml = `<section id="ingame"><h2>In-game performance</h2>`;
if (!game || game.verdict === "none") {
  gameHtml += `<p class="muted">${esc(game ? game.verdict_text : "No analysed matches for this player yet.")}</p>`;
} else {
  const fb = (k) => game.feedback.filter((f) => f.kind === k);
  gameHtml += verdict(game) + `<p class="muted">Last ${game.recent_games} analysed game(s) against the
    ${game.previous_games} before. Percentiles are against the pro benchmark when there is one.</p>
  <div class="cards">${game.overview.map((o) => `<div class="card"><div class="lbl">${esc(o.label)}</div>
    <div class="big">${o.recent == null ? "–" : o.fmt.replace(/\{:\.(\d)f\}/, (_, d) => Number(o.recent).toFixed(Number(d)))}${o.recent != null ? esc(o.unit) : ""}</div>
    <div class="lbl ${ARROW[o.trend][1]}">${ARROW[o.trend][0]} ${o.previous == null ? "no earlier games" :
      "was " + o.fmt.replace(/\{:\.(\d)f\}/, (_, d) => Number(o.previous).toFixed(Number(d))) + esc(o.unit)}</div></div>`).join("")}</div>
  <div class="split"><div><h3 class="win">What improved</h3><ul>${fb("improved").map((f) => `<li>${esc(f.text)}</li>`).join("") || `<li class="muted">Nothing clearly better yet.</li>`}</ul></div>
  <div><h3 class="loss">What went down</h3><ul>${fb("declined").map((f) => `<li>${esc(f.text)}</li>`).join("") || `<li class="muted">Nothing clearly worse.</li>`}</ul></div></div>
  <h3>What to change</h3>${suggestions(game.suggestions)}
  <details><summary>Every stat, recent vs before</summary>
  ${Object.entries(CATS).map(([k, label]) => {
    const rows = game.stats.filter((s) => s.category === k);
    return rows.length ? `<h4>${esc(label)}</h4><table><thead><tr><th>Stat</th><th>Before</th><th>Recent</th>
      <th>Pro percentile</th><th>Change</th></tr></thead><tbody>${rows.map((s) => `<tr>
      <td><a href="?player=${player}&metric=${s.id}#history">${esc(s.label)}</a></td>
      <td>${fmtMetric(METRICS[s.id], s.previous)}</td><td><strong>${fmtMetric(METRICS[s.id], s.recent)}</strong></td>
      <td>${s.recent_pct != null ? `${s.previous_pct != null ? Math.round(s.previous_pct) + " → " : ""}${Math.round(s.recent_pct)}` : "–"}</td>
      ${trendCell(s.trend)}</tr>`).join("")}</tbody></table>` : "";
  }).join("")}</details>`;
}
gameHtml += `<h3 id="history">Metric history</h3>
<form method="get"><input type="hidden" name="player" value="${player || ""}"><select name="metric">${opts}</select> <button>Show</button></form>
<p class="muted">${esc(METRICS[metric]?.help || "")}</p>
<div id="ch" class="chart" style="height:360px"></div></section>`;

main.innerHTML = `<h1>Performance</h1>
${players.length > 1 ? `<form method="get"><select name="player" onchange="this.form.submit()">${players.map((p) =>
  `<option value="${p.account_id}" ${p.account_id === player ? "selected" : ""}>${esc(p.name || p.account_id)}</option>`).join("")}</select></form>` : ""}
${aimHtml}${gameHtml}`;

if (window.Plotly) {
  const A = aim && aim.series && aim.series.flick_gain;
  if (A && A.length && document.getElementById("ch-aim")) {
    const x = A.map((_, i) => i + 1);
    Plotly.newPlot("ch-aim", [
      { x, y: A.map((p) => p.value), mode: "lines+markers", name: "Flick gain", text: A.map((p) => p.session), line: { color: "#e0a84a" } },
      { x: [1, Math.max(x.length, 2)], y: [1.03, 1.03], mode: "lines", name: "good range", line: { dash: "dot", color: "#5cc28a" } },
      { x: [1, Math.max(x.length, 2)], y: [0.97, 0.97], mode: "lines", showlegend: false, line: { dash: "dot", color: "#5cc28a" } },
    ], PLOT_LAYOUT("Flick gain per session (1.00 = lands on target)", { xaxis: { title: "session (oldest → newest)" } }), PLOT_CFG);
  }
  const H = ((data.series || {})[metric] || []).slice().reverse();
  if (H.length) {
    const med = (data.pro_median || {})[metric];
    const tr = [{ x: H.map((_, i) => i + 1), y: H.map((h) => h.value), mode: "lines+markers", name: "You",
      text: H.map((h) => "match " + h.match_id), line: { color: "#e0a84a" } }];
    if (med != null) tr.push({ x: [1, Math.max(H.length, 2)], y: [med, med], mode: "lines", name: "Pro median",
      line: { dash: "dash", color: "#5cc28a" } });
    Plotly.newPlot("ch", tr, PLOT_LAYOUT(METRICS[metric]?.label || metric,
      { xaxis: { title: "match (oldest → newest)" } }), PLOT_CFG);
  }
}
