// Worker "deadlock-aim" (AimCoach): pages (aim/public) and a JSON API over the aim sessions the
// PC agent uploads. Recording and analysis happen on the PC (uv run aimcoach).
import { bad, json, makeFetch, parseJSON, siteLinks } from "./common.js";
import { AIM_SCHEMA, ensureSchema, kvGet, kvPut, now } from "./db.js";

async function siteApi(req, env, url) {
  const db = env.DB, p = url.pathname;
  if (req.method === "GET" && p === "/api/state") {
    return json({ site: "aim", links: siteLinks(env), agent: await kvGet(db, "agent"), now: now() });
  }
  if (req.method === "GET" && p === "/api/catalog") return json((await kvGet(db, "catalog")) || {});
  if (req.method === "GET" && p === "/api/aim/sessions") {
    const { results } = await db.prepare(
      "SELECT id, started_at, ended_at, status, n_events, summary, report IS NOT NULL AS has_report " +
      "FROM aim_sessions ORDER BY started_at DESC LIMIT 200").all();
    return json(results.map((r) => ({ ...r, summary: parseJSON(r.summary) })));
  }
  if (req.method === "GET" && p === "/api/aim/report") {
    const row = await db.prepare("SELECT * FROM aim_sessions WHERE id=?").bind(url.searchParams.get("s")).first();
    return json(row ? { ...row, summary: parseJSON(row.summary), report: parseJSON(row.report) } : null);
  }
  return bad("not found", 404);
}

async function agentApi(req, env, url) {
  const db = env.DB;
  if (req.method === "GET" && url.pathname === "/api/agent/pull") return json({ now: now() });
  if (req.method === "POST" && url.pathname === "/api/agent/push") {
    const b = await req.json();
    const t = now();
    const stmts = [];
    if (b.heartbeat) stmts.push(kvPut(db, "agent", { ...b.heartbeat, last_seen: t }));
    if (b.catalog) stmts.push(kvPut(db, "catalog", b.catalog));
    for (const s of b.aim_sessions || []) {
      stmts.push(db.prepare(
        "INSERT INTO aim_sessions(id, started_at, ended_at, status, n_events, summary, report, updated_at) " +
        "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET started_at=excluded.started_at, " +
        "ended_at=excluded.ended_at, status=excluded.status, n_events=excluded.n_events, " +
        "summary=excluded.summary, report=COALESCE(excluded.report, report), updated_at=excluded.updated_at")
        .bind(s.id, s.started_at ?? null, s.ended_at ?? null, s.status ?? null, s.n_events ?? null,
              JSON.stringify(s.summary ?? null), s.report == null ? null : JSON.stringify(s.report), t));
    }
    for (let i = 0; i < stmts.length; i += 50) await db.batch(stmts.slice(i, i + 50));
    return json({ ok: true, applied: stmts.length });
  }
  return bad("not found", 404);
}

export default { fetch: makeFetch({ ensure: (db) => ensureSchema(db, AIM_SCHEMA), siteApi, agentApi }) };
