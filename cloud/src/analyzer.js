// Worker "deadlock-analyzer": the one site for ReplayCoach and AimCoach. Pages (analyzer/public),
// a JSON API for them, the agent API the PC uses to pull work and push results (matches,
// reports, performance, aim sessions), and the cron that queues new matches and (if the
// optional R2 binding exists) archives their replays. See analyzer/wrangler.jsonc and docs/DEPLOY.md.
import { bad, json, makeFetch, parseJSON, siteLinks } from "./common.js";
import { ANALYZER_SCHEMA, ensureSchema, kvGet, kvPut, now } from "./db.js";
import { archiveDemos, checkPlayers, demoKey } from "./ingest.js";
import { parsePlayerInput } from "./steam.js";

// The aim session recorded while this match was played: linked by match id once the PC synced
// it to the replay, else by time (the match started while the session was recording).
export async function aimForMatch(db, matchId, match) {
  let row = await db.prepare("SELECT * FROM aim_sessions WHERE summary LIKE ? ORDER BY started_at DESC LIMIT 1")
    .bind(`%"match_id":${Number(matchId)}%`).first();
  if (!row && match && match.start_time) {
    row = await db.prepare(
      "SELECT * FROM aim_sessions WHERE started_at <= ? AND COALESCE(ended_at, started_at + 21600) >= ? " +
      "ORDER BY started_at DESC LIMIT 1").bind(match.start_time + 300, match.start_time).first();
  }
  if (!row) return null;
  const rep = parseJSON(row.report);
  return { id: row.id, started_at: row.started_at, ended_at: row.ended_at,
           metrics: rep ? rep.metrics : null, recommendations: rep ? rep.recommendations : [],
           directions: rep ? rep.directions || null : null };
}

// ---- site API (what the pages read and the forms post) ----------------------------------------
async function siteApi(req, env, url, ctx) {
  const db = env.DB, p = url.pathname, q = url.searchParams;
  if (req.method === "GET" && p === "/api/state") {
    const [{ results: players }, agent, catalog] = await Promise.all([
      db.prepare("SELECT account_id, name, added_at, last_checked_at FROM players WHERE active=1 ORDER BY added_at").all(),
      kvGet(db, "agent"), kvGet(db, "catalog_version"),
    ]);
    const queued = await db.prepare("SELECT COUNT(*) AS n FROM matches WHERE status='queued'").first();
    const demos = await db.prepare(
      "SELECT COUNT(*) AS n, COALESCE(SUM(size),0) AS bytes FROM demos WHERE status='stored'").first();
    return json({ site: "analyzer", links: siteLinks(env), players, agent,
                  catalog_ready: !!catalog, queued: queued.n, demos, now: now() });
  }
  if (req.method === "GET" && p === "/api/catalog") {
    return json((await kvGet(db, "catalog")) || {});
  }
  if (req.method === "GET" && p === "/api/matches") {
    const player = q.get("player");
    const stmt = player
      ? db.prepare("SELECT * FROM matches WHERE account_id=? ORDER BY start_time DESC LIMIT 200").bind(Number(player))
      : db.prepare("SELECT * FROM matches ORDER BY start_time DESC LIMIT 200");
    return json((await stmt.all()).results);
  }
  if (req.method === "GET" && p === "/api/report") {
    const m = Number(q.get("m")), a = Number(q.get("a"));
    const [row, rep] = await Promise.all([
      db.prepare("SELECT * FROM matches WHERE match_id=? AND account_id=?").bind(m, a).first(),
      db.prepare("SELECT body FROM reports WHERE match_id=? AND account_id=?").bind(m, a).first(),
    ]);
    return json({ match: row, report: rep ? parseJSON(rep.body) : null,
                  aim: await aimForMatch(db, m, row) });
  }
  if (req.method === "GET" && p === "/api/trends") {
    const row = await db.prepare("SELECT body FROM trends WHERE account_id=?").bind(Number(q.get("player"))).first();
    return json(row ? parseJSON(row.body) : null);
  }
  if (req.method === "GET" && p === "/api/performance") {
    const [row, aim] = await Promise.all([
      q.get("player") && Number(q.get("player"))
        ? db.prepare("SELECT body, updated_at FROM trends WHERE account_id=?").bind(Number(q.get("player"))).first()
        : db.prepare("SELECT body, updated_at FROM trends ORDER BY updated_at DESC LIMIT 1").first(),
      kvGet(db, "aim_performance"),
    ]);
    const t = row ? parseJSON(row.body) : null;
    return json({ game: t ? t.performance || null : null, series: t ? t.series || {} : {},
                  pro_median: t ? t.pro_median || {} : {}, aim });
  }
  if (req.method === "GET" && p === "/api/aim/sessions") {
    const { results } = await db.prepare(
      "SELECT id, started_at, ended_at, status, n_events, summary, report IS NOT NULL AS has_report " +
      "FROM aim_sessions ORDER BY started_at DESC LIMIT 200").all();
    return json(results.map((r) => ({ ...r, summary: parseJSON(r.summary) })));
  }
  if (req.method === "GET" && p === "/api/aim/report") {
    const row = await db.prepare("SELECT * FROM aim_sessions WHERE id=?").bind(q.get("s")).first();
    return json(row ? { ...row, summary: parseJSON(row.summary), report: parseJSON(row.report) } : null);
  }
  if (req.method === "POST" && p === "/api/players") {
    const body = await req.json().catch(() => ({}));
    const acct = parsePlayerInput(body.text);
    if (acct == null) return bad("Paste a Steam profile link, SteamID64 or SteamID3.");
    await db.prepare(
      "INSERT INTO players(account_id, name, added_at, active) VALUES(?,?,?,1) " +
      "ON CONFLICT(account_id) DO UPDATE SET active=1, name=COALESCE(NULLIF(excluded.name,''), name)")
      .bind(acct, String(body.name || ""), now()).run();
    return json({ account_id: acct });
  }
  if (req.method === "POST" && p === "/api/players/remove") {
    const body = await req.json().catch(() => ({}));
    await db.prepare("UPDATE players SET active=0 WHERE account_id=?").bind(Number(body.account_id)).run();
    return json({ ok: true });
  }
  if (req.method === "POST" && (p === "/api/players/check" || p === "/api/matches/retry")) {
    const body = await req.json().catch(() => ({}));
    if (p === "/api/players/check") {
      // Check deadlock-api now (cron does this every 15 min) and ask the PC to poll too.
      await checkPlayers(env);
      ctx.waitUntil(archiveDemos(env));
    }
    await db.prepare("INSERT INTO commands(kind, payload, created_at) VALUES(?,?,?)")
      .bind(p === "/api/players/check" ? "poll_players" : "retry_match", JSON.stringify(body), now()).run();
    return json({ ok: true });
  }
  return bad("not found", 404);
}

// ---- agent API (the PC) -----------------------------------------------------------------------
async function agentApi(req, env, url) {
  const db = env.DB;
  if (req.method === "GET" && url.pathname === "/api/agent/pull") {
    const [players, commands, queued, demos] = await Promise.all([
      db.prepare("SELECT account_id, name, active, added_at FROM players").all(),
      db.prepare("SELECT id, kind, payload FROM commands WHERE done_at IS NULL ORDER BY id LIMIT 100").all(),
      db.prepare("SELECT * FROM matches WHERE status='queued' ORDER BY start_time LIMIT 200").all(),
      db.prepare("SELECT match_id, size FROM demos WHERE status='stored' ORDER BY match_id").all(),
    ]);
    return json({
      players: players.results,
      commands: commands.results.map((c) => ({ ...c, payload: parseJSON(c.payload) })),
      queued: queued.results, demos: demos.results, now: now(),
    });
  }
  if (req.method === "GET" && url.pathname === "/api/agent/demo") {
    const obj = env.DEMOS && await env.DEMOS.get(demoKey(Number(url.searchParams.get("m"))));
    if (!obj) return bad("no such demo", 404);
    return new Response(obj.body, { headers: {
      "content-type": "application/x-bzip2", "content-length": String(obj.size) } });
  }
  if (req.method === "POST" && url.pathname === "/api/agent/push") {
    const b = await req.json();
    const t = now();
    const stmts = [];
    if (b.heartbeat) stmts.push(kvPut(db, "agent", { ...b.heartbeat, last_seen: t }));
    if (b.catalog) {
      stmts.push(kvPut(db, "catalog", b.catalog));
      stmts.push(kvPut(db, "catalog_version", b.catalog.version || t));
    }
    for (const m of b.matches || []) {
      stmts.push(db.prepare(
        "INSERT INTO matches(match_id, account_id, start_time, duration_s, hero_id, result, kills, " +
        "deaths, assists, net_worth, status, error, score, tier, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) " +
        "ON CONFLICT(match_id, account_id) DO UPDATE SET start_time=excluded.start_time, " +
        "duration_s=excluded.duration_s, hero_id=excluded.hero_id, result=excluded.result, " +
        "kills=excluded.kills, deaths=excluded.deaths, assists=excluded.assists, " +
        "net_worth=excluded.net_worth, status=excluded.status, error=excluded.error, " +
        "score=excluded.score, tier=excluded.tier, updated_at=excluded.updated_at").bind(
        m.match_id, m.account_id, m.start_time ?? null, m.duration_s ?? null, m.hero_id ?? null,
        m.result ?? null, m.kills ?? null, m.deaths ?? null, m.assists ?? null, m.net_worth ?? null,
        m.status, m.error ?? null, m.score ?? null, m.tier ?? null, t));
    }
    for (const r of b.reports || []) {
      stmts.push(db.prepare(
        "INSERT INTO reports(match_id, account_id, body, updated_at) VALUES(?,?,?,?) " +
        "ON CONFLICT(match_id, account_id) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at")
        .bind(r.match_id, r.account_id, JSON.stringify(r.body), t));
    }
    if (b.aim_performance) stmts.push(kvPut(db, "aim_performance", b.aim_performance));
    for (const s of b.aim_sessions || []) {
      stmts.push(db.prepare(
        "INSERT INTO aim_sessions(id, started_at, ended_at, status, n_events, summary, report, updated_at) " +
        "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET started_at=excluded.started_at, " +
        "ended_at=excluded.ended_at, status=excluded.status, n_events=excluded.n_events, " +
        "summary=excluded.summary, report=COALESCE(excluded.report, report), updated_at=excluded.updated_at")
        .bind(s.id, s.started_at ?? null, s.ended_at ?? null, s.status ?? null, s.n_events ?? null,
              JSON.stringify(s.summary ?? null), s.report == null ? null : JSON.stringify(s.report), t));
    }
    for (const tr of b.trends || []) {
      stmts.push(db.prepare(
        "INSERT INTO trends(account_id, body, updated_at) VALUES(?,?,?) " +
        "ON CONFLICT(account_id) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at")
        .bind(tr.account_id, JSON.stringify(tr.body), t));
    }
    // The PC has these replays (or the analysis), so the R2 copy can go.
    for (const mid of b.demos_taken || []) {
      if (env.DEMOS) await env.DEMOS.delete(demoKey(mid));
      stmts.push(db.prepare("UPDATE demos SET status='taken', taken_at=? WHERE match_id=?").bind(t, mid));
    }
    for (const id of b.done_commands || []) {
      stmts.push(db.prepare("UPDATE commands SET done_at=? WHERE id=?").bind(t, id));
    }
    // D1 batches are transactions; keep each one small.
    for (let i = 0; i < stmts.length; i += 50) await db.batch(stmts.slice(i, i + 50));
    return json({ ok: true, applied: stmts.length });
  }
  return bad("not found", 404);
}

const ensure = (db) => ensureSchema(db, ANALYZER_SCHEMA);

export default {
  fetch: makeFetch({ ensure, siteApi, agentApi }),

  async scheduled(event, env, ctx) {
    await ensure(env.DB);
    ctx.waitUntil((async () => {
      const n = await checkPlayers(env);
      const d = await archiveDemos(env);
      console.log(`queued ${n} new match(es), archived ${d} replay(s)`);
    })());
  },
};
