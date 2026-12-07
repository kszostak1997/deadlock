import { api, catalog, esc, fmtMetric, header, PLOT_CFG, PLOT_LAYOUT, qs } from "./app.js";

const main = document.getElementById("main");
const [st, cat] = await Promise.all([header("trends"), catalog()]);
const players = st ? st.players : [];
const player = Number(qs("player")) || (players[0] && players[0].account_id);
const metric = qs("metric") || "souls_per_min";
const METRICS = Object.fromEntries((cat.replay_metrics || []).map((x) => [x.id, x]));
const CATS = cat.replay_categories || {};
const t = player ? await api(`/api/trends?player=${player}`) : null;

const opts = Object.entries(CATS).map(([k, label]) => `<optgroup label="${esc(label)}">${
  (cat.replay_metrics || []).filter((x) => x.category === k).map((x) =>
    `<option value="${x.id}" ${x.id === metric ? "selected" : ""}>${esc(x.label)}</option>`).join("")}</optgroup>`).join("");
main.innerHTML = `<h1>Trends</h1>
<form method="get"><select name="player">${players.map((p) => `<option value="${p.account_id}"
  ${p.account_id === player ? "selected" : ""}>${esc(p.name || p.account_id)}</option>`).join("")}</select>
  <select name="metric">${opts}</select> <button>Show</button></form>
${t && t.focus && t.focus.length ? `<h2>Focus areas (last 10 games)</h2>
<p class="muted">Gaps to the pros that keep coming back, not one bad game.</p>
<table><thead><tr><th>Metric</th><th>Your median</th><th>Pro percentile</th><th>Games behind</th><th>Tip</th></tr></thead>
<tbody>${t.focus.map((f) => `<tr><td><a href="?player=${player}&metric=${f.metric}">${esc(f.label)}</a></td>
  <td>${fmtMetric(METRICS[f.metric], f.median_value)}</td><td>${Math.round(f.median_percentile)}</td>
  <td>${f.gap_games} of ${f.games}</td><td class="muted">${esc(f.tip)}</td></tr>`).join("")}</tbody></table>` : ""}
<h2>${esc(METRICS[metric]?.label || metric)}</h2>
<p class="muted">${esc(METRICS[metric]?.help || "")}</p>
<div id="ch" class="chart" style="height:400px"></div>
${!t ? `<p class="muted">No analysed matches yet.</p>` : ""}`;

if (t && window.Plotly) {
  const H = ((t.series || {})[metric] || []).slice().reverse();
  const med = (t.pro_median || {})[metric];
  const tr = [{ x: H.map((_, i) => i + 1), y: H.map((h) => h.value), mode: "lines+markers", name: "You",
    text: H.map((h) => "match " + h.match_id), line: { color: "#e0a84a" } }];
  if (med != null) tr.push({ x: [1, Math.max(H.length, 2)], y: [med, med], mode: "lines", name: "Pro median",
    line: { dash: "dash", color: "#5cc28a" } });
  Plotly.newPlot("ch", tr, PLOT_LAYOUT(METRICS[metric]?.label || metric,
    { xaxis: { title: "match (oldest → newest)" } }), PLOT_CFG);
}
