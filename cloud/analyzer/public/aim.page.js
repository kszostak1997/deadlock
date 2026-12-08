import { api, esc, fmtDur, fmtTime, header } from "./app.js";

const main = document.getElementById("main");
header("aim");
const sessions = await api("/api/aim/sessions");
main.innerHTML = `<h1>Aim sessions</h1>
<p class="muted">Recorded by the Deadlock Coach desktop app while you play (Aim tracking tab).
Each report is made from your physical mouse movement, using the DPI and in-game sensitivity
set in the app. Trends across sessions are on <a href="/performance.html">Performance</a>.</p>
<table><thead><tr><th>When</th><th>Length</th><th>Matches</th><th>Flicks</th><th>Flick gain</th><th></th></tr></thead><tbody>
${sessions.map((s) => {
  const sm = s.summary || {};
  return `<tr><td>${fmtTime(s.started_at)}</td><td>${fmtDur((s.ended_at || 0) - s.started_at)}</td>
  <td>${(sm.matches || []).map((m) => esc(m.match_id) + (m.est_sensitivity ? ` <span class="muted">(sens ${m.est_sensitivity.toFixed(3)})</span>` : "")).join(", ") || "–"}</td>
  <td>${sm.flicks ?? "–"}</td><td>${sm.flick_gain != null ? sm.flick_gain.toFixed(2) : "–"}</td>
  <td>${s.has_report ? `<a href="/aim-report.html?s=${encodeURIComponent(s.id)}">Aim report</a>` : `<span class="muted">${esc(s.status || "")}</span>`}</td></tr>`;
}).join("") || `<tr><td colspan="6" class="muted">No sessions yet. Start aim tracking in the desktop app and play.</td></tr>`}
</tbody></table>`;
