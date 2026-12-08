import { aimDirections, aimRecs, api, catalog, esc, fmtDur, fmtMetric, fmtTime, header, hero, PLOT_CFG, PLOT_LAYOUT, qs, STATUS } from "./app.js";

const main = document.getElementById("main");
header("matches");
const [cat, data] = await Promise.all([catalog(), api(`/api/report?m=${qs("m")}&a=${qs("a")}`)]);
const m = data.match || { match_id: qs("m") };
const rep = data.report;
const METRICS = Object.fromEntries((cat.replay_metrics || []).map((x) => [x.id, x]));
const CATS = cat.replay_categories || {};

let html = `<p><a href="/">← Matches</a></p>
<h1>Match ${esc(m.match_id)}${m.hero_id ? ` · ${esc(hero(cat, m.hero_id))}` : ""}
  ${m.result ? `<span class="${esc(m.result)}">· ${esc(m.result)}</span>` : ""}</h1>
<p class="muted">${fmtTime(m.start_time)} · ${fmtDur(m.duration_s)} ·
  <span class="pill ${esc(m.status)}">${esc(STATUS[m.status] || m.status || "")}</span>
  ${rep ? ` · ${rep.tier === "replay" ? "full replay analysis" : "quick report from match data"}` : ""}</p>`;

const aim = data.aim;
const aimHtml = aim && aim.metrics ? `<section id="aim"><h2>Aim in this match</h2>
  <p class="muted">From the aim session recorded while you played
  (<a href="/aim-report.html?s=${encodeURIComponent(aim.id)}">full aim report</a>).</p>
  <div class="cards">${[["Flick gain", aim.metrics.flick_gain, 2], ["Clean flicks", aim.metrics.clean_pct, 0, "%"],
    ["Corrections / flick", aim.metrics.corrections_per_flick, 2], ["Hold jitter", aim.metrics.hold_jitter_deg, 2, "°"],
    ["cm per 360°", aim.metrics.cm_per_360, 1]].map(([l, v, d, u]) => `<div class="card"><div class="lbl">${l}</div>
    <div class="big">${v == null ? "–" : Number(v).toFixed(d) + (u || "")}</div></div>`).join("")}</div>
  ${aimRecs(aim.recommendations)}${aimDirections(aim.directions)}</section>`
  : `<section id="aim"><h2>Aim in this match</h2><p class="muted">No aim session covers this match. Turn on aim
  tracking in the desktop app before you play.</p></section>`;

if (!rep) {
  html += `<p class="muted">No report yet. It appears once your PC has analysed the match.</p>` + aimHtml;
} else {
  const cmp = rep.compare || {};
  html += `<div class="cards"><div class="card"><div class="lbl">Pro score</div>
    <div class="big">${rep.overall != null ? Math.round(rep.overall) : "–"}</div>
    <div class="lbl">0–100, 50 = median pro</div></div>
    ${Object.entries(CATS).map(([k, label]) => `<div class="card"><div class="lbl">${esc(label)}</div>
      <div class="big">${rep.scores && rep.scores[k] != null ? Math.round(rep.scores[k]) : "–"}</div></div>`).join("")}</div>`;
  if (rep.overall == null) html += `<p class="note">No pro comparison yet: the benchmark fills
    itself once pro Steam ids are added on your PC's ReplayCoach Pro benchmark page.</p>`;
  if (rep.gap && rep.gap.length) {
    html += `<section><h2>Biggest gaps to the pros</h2>${rep.gap.map((g) => `<div class="gap">
      <strong>${esc(g.label)}</strong>: you ${fmtMetric(METRICS[g.metric], g.value)}, pro median
      ${fmtMetric(METRICS[g.metric], g.pro_median)} (better than ${Math.round(g.percentile)}% of pro games)
      <div class="tip">${esc(g.tip)}</div></div>`).join("")}</section>`;
  }
  for (const n of rep.notes || []) html += `<p class="note">${esc(n)}</p>`;
  const P = rep.charts && rep.charts.plays;
  if (P) {
    const ca = rep.charts.checks_active || {};
    const mmss = (t) => `${Math.floor(t)}:${String(Math.round((t % 1) * 60)).padStart(2, "0")}`;
    html += `<section id="plays"><h2>Plays</h2><p class="muted">Moments worth rewatching. Red = mistake
      (more ! = worse), green = good play.${ca.tools && ca.tools.length ? ` Checked for ${esc(ca.hero || "your hero")}:
      ${esc(ca.tools.join(", "))}.` : ""}</p>${P.rows.length ? `<table class="plays">${P.rows.map((p) => `<tr>
      <td>${mmss(p.t)}</td><td style="color:${p.kind === "bad" ? "#e06a5a" : "#5cc28a"}">${p.kind === "bad" ? "!".repeat(p.severity) : "✓"}</td>
      <td><strong>${esc(p.title)}</strong>${p.detail ? ` <span class="muted">${esc(p.detail)}</span>` : ""}
      ${p.tip && p.kind === "bad" ? `<div class="tip">${esc(p.tip)}</div>` : ""}</td></tr>`).join("")}</table>`
      : `<p class="muted">No flagged moments in this match.</p>`}</section>`;
  }
  html += aimHtml;
  for (const [k, label] of Object.entries(CATS)) {
    const rows = (cat.replay_metrics || []).filter((x) => x.category === k && x.id in rep.metrics
      && !(x.id.startsWith("play_") && !rep.metrics[x.id]));
    if (!rows.length) continue;
    html += `<section id="${k}"><h2>${esc(label)}</h2><table><thead><tr><th>Metric</th><th>You</th>
      <th>Pro median</th><th>Pro middle half</th><th>vs pros</th></tr></thead>
      ${rows.map((x) => { const c = cmp[x.id] || {}; return `<tr title="${esc(x.help)}"><td>${esc(x.label)}</td>
        <td><strong>${fmtMetric(x, rep.metrics[x.id])}</strong></td>
        <td>${c.pro_median != null ? fmtMetric(x, c.pro_median) : "–"}</td>
        <td class="muted">${c.pro_p25 != null ? `${fmtMetric(x, c.pro_p25)} – ${fmtMetric(x, c.pro_p75)}` : ""}
          ${c.scope === "all heroes" ? `<span title="Not enough pro games on this hero yet">*</span>` : ""}</td>
        <td>${c.percentile != null ? `<div class="bar" title="Better than ${Math.round(c.percentile)}% of pro games">
          <span class="${c.percentile >= 50 ? "good" : c.percentile < 25 ? "bad" : ""}" style="width:${c.percentile}%"></span></div>` : ""}</td></tr>`; }).join("")}
      </table>${k === "economy" ? `<div id="ch-economy" class="chart"></div><div id="ch-sources" class="chart"></div>` : ""}
      ${k === "items" && rep.charts.items ? `<h3>Build timeline</h3><table>${rep.charts.items.timeline.map((it) =>
        `<tr><td>${it.t.toFixed(1)} min</td><td>${esc(it.name)}${it.sold ? ` <span class="muted">(sold)</span>` : ""}</td>
         <td class="muted">${it.tier ? "T" + it.tier : ""}</td></tr>`).join("")}</table>` : ""}
      ${k === "abilities" && rep.charts.abilities ? `<table><tr><th>Ability</th><th>Casts</th><th>Cooldown</th><th>Efficiency</th></tr>
        ${rep.charts.abilities.rows.map((a) => `<tr><td>${esc(a.name || a.ability_id)}</td><td>${a.uses}</td>
          <td>${a.cooldown_s} s</td><td>${a.efficiency}%</td></tr>`).join("")}</table>` : ""}
      ${k === "combat" ? `<div id="ch-map" class="chart" style="height:520px"></div>` : ""}</section>`;
  }
}
main.innerHTML = html;

if (rep && window.Plotly) {
  const R = rep.charts || {};
  if (R.net_worth) {
    const tr = [{ x: R.net_worth.t, y: R.net_worth.v, name: "Net worth", line: { color: "#e0a84a" } }];
    if (R.unspent) tr.push({ x: R.unspent.t, y: R.unspent.v, name: "Unspent souls", line: { color: "#8a9099" } });
    Plotly.newPlot("ch-economy", tr, PLOT_LAYOUT("Souls over time", { xaxis: { title: "minute" } }), PLOT_CFG);
  }
  if (R.soul_sources) Plotly.newPlot("ch-sources", [{ type: "pie", labels: R.soul_sources.labels,
    values: R.soul_sources.values, hole: 0.5 }], PLOT_LAYOUT("Where your souls came from"), PLOT_CFG);
  if (document.getElementById("ch-map")) {
    const tr = [];
    if (R.path) tr.push({ x: R.path.x, y: R.path.y, mode: "markers", name: "Your path",
      marker: { size: 3, color: R.path.t, colorscale: "Viridis", opacity: 0.5 }, text: R.path.t.map((t) => t + " min") });
    const S = (R.route && R.route.stops) || [];
    if (S.length) tr.push({ x: S.map((s) => s.x), y: S.map((s) => s.y), mode: "markers+lines",
      name: "Farm route (after 10:00)", line: { width: 1, dash: "dot" },
      marker: { size: 9, symbol: S.map((s) => s.kind === "camp" ? "diamond" : "circle"),
                color: S.map((s) => s.kind === "camp" ? "#5cc28a" : "#d9b44a") },
      text: S.map((s) => `${s.t} min, ${s.kind} (${s.n})`) });
    if (R.deaths) tr.push({ x: R.deaths.rows.map((d) => d.x), y: R.deaths.rows.map((d) => d.y),
      mode: "markers", name: "Deaths",
      marker: { size: 12, symbol: "x", color: R.deaths.rows.map((d) => d.isolated || d.outnumbered ? "#e06a5a" : "#e6e6e6") },
      text: R.deaths.rows.map((d) => `${d.t} min${d.isolated ? " (alone)" : ""}` +
        (d.outnumbered ? ` (outnumbered ${d.enemies_near} v ${(d.allies_near || 0) + 1})` : "")) });
    if (tr.length) Plotly.newPlot("ch-map", tr, PLOT_LAYOUT("Map: path, farm route and deaths",
      { xaxis: { visible: false }, yaxis: { visible: false, scaleanchor: "x" } }), PLOT_CFG);
  }
}
