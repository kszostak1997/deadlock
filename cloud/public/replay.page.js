import { api, catalog, esc, fmtDur, fmtTime, header, hero, qs, STATUS } from "./app.js";

const main = document.getElementById("main");
const player = qs("player");

async function render(msg = "") {
  const [st, cat, matches] = await Promise.all([header("replay"), catalog(),
    api("/api/matches" + (player ? `?player=${encodeURIComponent(player)}` : ""))]);
  const players = st ? st.players : [];
  const name = (a) => (players.find((p) => p.account_id === a) || {}).name || a;
  main.innerHTML = `
<h1>ReplayCoach</h1>
${msg ? `<p class="note">${esc(msg)}</p>` : ""}
<section><h2>Players</h2>
<form class="add" id="add"><label>Steam profile link, SteamID64 or SteamID3
  <input name="text" required placeholder="https://steamcommunity.com/profiles/7656…"></label>
  <label>Name (optional)<input name="name"></label><button>Track</button></form>
<table><thead><tr><th>Player</th><th>Added</th><th>Last checked</th><th></th></tr></thead><tbody>
${players.map((p) => `<tr><td><a href="?player=${p.account_id}">${esc(p.name || p.account_id)}</a>
  <span class="muted">${p.account_id}</span></td><td>${fmtTime(p.added_at)}</td>
  <td>${fmtTime(p.last_checked_at) || "<span class=muted>not yet</span>"}</td>
  <td class="row-actions"><button data-remove="${p.account_id}">Stop tracking</button></td></tr>`).join("")
  || `<tr><td colspan="4" class="muted">No players yet. Add your Steam profile above.</td></tr>`}
</tbody></table>
<p><button id="check">Check for new matches now</button>
<span class="muted">The site also checks every 15 minutes, even when your PC is off.</span></p>
</section>
<section><h2>Matches${player ? ` of ${esc(name(Number(player)))} · <a href="/replay.html">all</a>` : ""}</h2>
<table><thead><tr><th>When</th><th>Player</th><th>Hero</th><th>Result</th><th>K/D/A</th><th>Length</th>
<th>Status</th><th>Pro score</th><th></th></tr></thead><tbody>
${matches.map((m) => `<tr><td>${fmtTime(m.start_time)}</td><td>${esc(name(m.account_id))}</td>
  <td>${esc(hero(cat, m.hero_id))}</td><td class="${esc(m.result || "")}">${esc(m.result || "")}</td>
  <td>${m.kills ?? "–"}/${m.deaths ?? "–"}/${m.assists ?? "–"}</td><td>${fmtDur(m.duration_s)}</td>
  <td><span class="pill ${esc(m.status)}">${esc(STATUS[m.status] || m.status)}</span>
    ${m.error ? `<div class="err">${esc(m.error)}</div>` : ""}</td>
  <td>${m.score != null ? Math.round(m.score) : "–"}</td>
  <td class="row-actions">${["analyzed", "metadata", "metadata_only"].includes(m.status)
    ? `<a href="/report.html?m=${m.match_id}&a=${m.account_id}">Report</a>` : ""}
    ${["error", "metadata_only"].includes(m.status) ? `<button data-retry="${m.match_id}">Retry</button>` : ""}</td></tr>`).join("")
  || `<tr><td colspan="9" class="muted">No matches yet.</td></tr>`}
</tbody></table></section>`;

  document.getElementById("add").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      const r = await api("/api/players", { text: f.get("text"), name: f.get("name") });
      render(`Tracking ${r.account_id}. Recent matches appear within 15 minutes and are analysed when your PC is on.`);
    } catch (err) { render(err.message); }
  };
  document.getElementById("check").onclick = async () => {
    await api("/api/players/check", {}).catch(() => null);
    render("Checked for new matches.");
  };
  main.querySelectorAll("[data-remove]").forEach((b) => b.onclick = async () => {
    await api("/api/players/remove", { account_id: Number(b.dataset.remove) });
    render();
  });
  main.querySelectorAll("[data-retry]").forEach((b) => b.onclick = async () => {
    await api("/api/matches/retry", { match_id: Number(b.dataset.retry) });
    render("Retry sent to your PC.");
  });
}

render();
