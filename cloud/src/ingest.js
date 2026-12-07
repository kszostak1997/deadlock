// Cron: check each tracked player's match history on deadlock-api and queue new matches, so
// none are missed while the PC is off. The PC agent picks up "queued" rows when it runs.
import { now } from "./db.js";

const API = "https://api.deadlock-api.com";
const FIRST_BACKFILL = 5;           // newest matches queued when a player is first checked
const MAX_AGE_S = 3 * 86400;        // never queue matches older than this before the player was added

export function parseHistory(data) {
  if (data && !Array.isArray(data)) {
    for (const k of ["matches", "data", "match_history"]) {
      if (Array.isArray(data[k])) { data = data[k]; break; }
    }
  }
  if (!Array.isArray(data)) throw new Error("match history is not a list");
  return data.filter((it) => it && it.match_id != null && it.start_time != null).map((it) => {
    let result = null;
    if (it.player_match_outcome != null) result = Number(it.player_match_outcome) === 0 ? "win" : "loss";
    else if (it.player_team != null && it.match_result != null)
      result = Number(it.player_team) === Number(it.match_result) ? "win" : "loss";
    return {
      match_id: Number(it.match_id), start_time: Number(it.start_time),
      duration_s: it.match_duration_s ?? it.duration_s ?? null, hero_id: it.hero_id ?? null,
      kills: it.player_kills ?? null, deaths: it.player_deaths ?? null,
      assists: it.player_assists ?? null, net_worth: it.net_worth ?? null, result,
    };
  });
}

// Which history entries to queue for one player.
export function newMatches(history, known, player) {
  const fresh = history.filter((h) => !known.has(h.match_id))
    .filter((h) => h.start_time >= player.added_at - MAX_AGE_S)
    .sort((a, b) => b.start_time - a.start_time);
  return player.last_checked_at == null ? fresh.slice(0, FIRST_BACKFILL) : fresh;
}

export async function checkPlayers(env, fetchImpl = fetch) {
  const db = env.DB;
  const { results: players } = await db.prepare("SELECT * FROM players WHERE active=1").all();
  const headers = { "User-Agent": "deadlock-analyzer (cloudflare worker)", Accept: "application/json" };
  if (env.DEADLOCK_API_KEY) headers["X-API-KEY"] = env.DEADLOCK_API_KEY;
  let queued = 0;
  for (const p of players) {
    let history;
    try {
      const r = await fetchImpl(`${API}/v1/players/${p.account_id}/match-history`, { headers });
      if (!r.ok) { console.log(`history ${p.account_id}: HTTP ${r.status}`); continue; }
      history = parseHistory(await r.json());
    } catch (e) {
      console.log(`history ${p.account_id}: ${e}`);
      continue;
    }
    const { results: rows } = await db
      .prepare("SELECT match_id FROM matches WHERE account_id=?").bind(p.account_id).all();
    const known = new Set(rows.map((r) => r.match_id));
    const add = newMatches(history, known, p);
    const t = now();
    const stmts = add.map((h) => db.prepare(
      "INSERT OR IGNORE INTO matches(match_id, account_id, start_time, duration_s, hero_id, " +
      "result, kills, deaths, assists, net_worth, status, updated_at) " +
      "VALUES(?,?,?,?,?,?,?,?,?,?,'queued',?)").bind(
      h.match_id, p.account_id, h.start_time, h.duration_s, h.hero_id, h.result, h.kills,
      h.deaths, h.assists, h.net_worth, t));
    stmts.push(db.prepare("UPDATE players SET last_checked_at=? WHERE account_id=?")
      .bind(t, p.account_id));
    await db.batch(stmts);
    queued += add.length;
  }
  return queued;
}


// ---- replay archive (R2) ------------------------------------------------------------------------
// Each replay is ~2 subrequests (the free plan allows 50 per run). Without a deadlock-api key
// the salts endpoint allows only a few calls an hour, so take one per run.
const demosPerRun = (env) => (env.DEADLOCK_API_KEY ? 4 : 1);
const MAX_ATTEMPTS = 24;               // replays usually appear minutes after a match ends
const RETRY_S = [600, 900, 1800, 3600, 7200];

export const demoKey = (matchId) => `demos/${matchId}.dem.bz2`;

export function replayUrl(salts, matchId) {
  if (salts.demo_url) return salts.demo_url;
  if (salts.cluster_id == null || salts.replay_salt == null) throw new Error("salts have no replay");
  return `http://replay${salts.cluster_id}.valve.net/1422450/${matchId}_${salts.replay_salt}.dem.bz2`;
}

// Copy replays of queued/unfinished matches into R2 before Valve deletes them (~10 days).
export async function archiveDemos(env, fetchImpl = fetch) {
  if (!env.DEMOS) return 0;
  const db = env.DB;
  const t = now();
  // New candidates: matches the PC hasn't downloaded or analysed yet.
  await db.prepare(
    "INSERT OR IGNORE INTO demos(match_id, status, next_try_at) SELECT DISTINCT match_id, 'waiting', ? " +
    "FROM matches WHERE status IN ('queued','pending','metadata','downloading','error')").bind(t).run();
  const { results } = await db.prepare(
    "SELECT d.* FROM demos d WHERE d.status='waiting' AND (d.next_try_at IS NULL OR d.next_try_at<=?) " +
    "AND EXISTS (SELECT 1 FROM matches m WHERE m.match_id=d.match_id AND " +
    "m.status IN ('queued','pending','metadata','downloading','error')) " +
    "ORDER BY d.match_id DESC LIMIT ?").bind(t, demosPerRun(env)).all();
  const headers = { "User-Agent": "deadlock-analyzer (cloudflare worker)" };
  const apiHeaders = { ...headers, Accept: "application/json" };
  if (env.DEADLOCK_API_KEY) apiHeaders["X-API-KEY"] = env.DEADLOCK_API_KEY;
  let stored = 0;
  for (const d of results) {
    const attempts = d.attempts + 1;
    try {
      const sr = await fetchImpl(`${API}/v1/matches/${d.match_id}/salts`, { headers: apiHeaders });
      if (!sr.ok) throw new Error(`salts HTTP ${sr.status}`);
      const url = replayUrl(await sr.json(), d.match_id);
      const r = await fetchImpl(url, { headers });
      if (!r.ok) throw new Error(`replay HTTP ${r.status}`);
      const len = Number(r.headers.get("content-length"));
      let body = r.body;
      if (len > 0 && typeof FixedLengthStream !== "undefined") {
        const fl = new FixedLengthStream(len);
        r.body.pipeTo(fl.writable).catch(() => {});
        body = fl.readable;
      } else if (!len) {
        body = await r.arrayBuffer();
      }
      const obj = await env.DEMOS.put(demoKey(d.match_id), body,
        { httpMetadata: { contentType: "application/x-bzip2" } });
      await db.prepare("UPDATE demos SET status='stored', size=?, attempts=?, error=NULL, stored_at=? WHERE match_id=?")
        .bind(obj ? obj.size : len || null, attempts, now(), d.match_id).run();
      stored++;
    } catch (e) {
      const gaveUp = attempts >= MAX_ATTEMPTS;
      const wait = RETRY_S[Math.min(attempts - 1, RETRY_S.length - 1)];
      await db.prepare("UPDATE demos SET status=?, attempts=?, error=?, next_try_at=? WHERE match_id=?")
        .bind(gaveUp ? "failed" : "waiting", attempts, String(e.message || e).slice(0, 300), now() + wait, d.match_id).run();
    }
  }
  return stored;
}
