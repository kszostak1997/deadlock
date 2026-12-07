import { api, catalog, esc, fmtMetric, header, PLOT_CFG, PLOT_LAYOUT, qs } from "./app.js";

const main = document.getElementById("main");
header("aim");
const [cat, s] = await Promise.all([catalog(), api(`/api/aim/report?s=${encodeURIComponent(qs("s"))}`)]);
const rep = s && s.report;
const M = cat.aim_metrics || [];
let html = `<p><a href="/aim.html">← Sessions</a></p><h1>Aim report <span class="muted">session ${esc(qs("s"))}</span></h1>`;
if (!rep) {
  html += `<p class="muted">Not analysed yet.</p>`;
} else {
  html += `<p class="muted">Mouse-only analysis over ${Math.round(rep.look_minutes)} minutes of mouse-look.
  Degrees per count ${rep.deg_per_count.toFixed(5)}, ${esc(rep.dpc_source)}. Without the replay the
  target is inferred from where your aim came to rest, so treat these as estimates.</p>
  <h2>Recommendations</h2>` + (rep.recommendations.length ? `<ul>${rep.recommendations.map((r) =>
    `<li><strong>${esc(r.kind[0].toUpperCase() + r.kind.slice(1))}${r.change_pct != null ? ` ${r.change_pct > 0 ? "+" : ""}${r.change_pct}%` : ""}</strong>
     ${r.confidence ? `<span class="muted">(${esc(r.confidence)} confidence)</span>` : ""}: ${esc(r.why)}</li>`).join("")}</ul>`
    : `<p class="muted">Nothing to change from this session.</p>`) +
  `<div id="ch-gain" class="chart" style="height:360px"></div>`;
  for (const [g, label] of Object.entries(cat.aim_groups || {})) {
    html += `<h2>${esc(label)}</h2><table><thead><tr><th>Metric</th><th>You</th><th>Good</th><th></th></tr></thead>
    ${M.filter((x) => x.group === g).map((x) => `<tr><td>${esc(x.label)}</td>
      <td>${fmtMetric(x, rep.metrics[x.id])}${x.unit && x.unit !== "%" && rep.metrics[x.id] != null ? " " + esc(x.unit) : ""}</td>
      <td class="muted">${esc(x.good)}</td><td class="muted">${esc(x.help)}</td></tr>`).join("")}</table>`;
  }
}
main.innerHTML = html;
const G = rep && rep.charts && rep.charts.gain_vs_amp;
if (G && G.amp.length && window.Plotly) {
  Plotly.newPlot("ch-gain", [
    { x: G.amp, y: G.gain, mode: "markers", name: "Flicks", marker: { size: 5, color: "#e0a84a", opacity: 0.6 } },
    { x: [0, Math.max(...G.amp)], y: [1, 1], mode: "lines", name: "Perfect", line: { dash: "dash", color: "#5cc28a" } }],
    PLOT_LAYOUT("Flick gain by flick size", { xaxis: { title: "flick size (°)" }, yaxis: { title: "gain" } }), PLOT_CFG);
}
