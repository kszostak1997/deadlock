// D1 schemas (one database per Worker). Created on first use, so there is no migration step.
export const ANALYZER_SCHEMA = [
  `CREATE TABLE IF NOT EXISTS players (
     account_id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
     added_at REAL NOT NULL, active INTEGER NOT NULL DEFAULT 1, last_checked_at REAL)`,
  `CREATE TABLE IF NOT EXISTS matches (
     match_id INTEGER NOT NULL, account_id INTEGER NOT NULL, start_time REAL, duration_s REAL,
     hero_id INTEGER, result TEXT, kills INTEGER, deaths INTEGER, assists INTEGER,
     net_worth INTEGER, status TEXT NOT NULL, error TEXT, score REAL, tier TEXT,
     updated_at REAL, PRIMARY KEY (match_id, account_id))`,
  `CREATE INDEX IF NOT EXISTS matches_by_player ON matches(account_id, start_time)`,
  `CREATE TABLE IF NOT EXISTS reports (
     match_id INTEGER NOT NULL, account_id INTEGER NOT NULL, body TEXT NOT NULL,
     updated_at REAL, PRIMARY KEY (match_id, account_id))`,
  `CREATE TABLE IF NOT EXISTS trends (account_id INTEGER PRIMARY KEY, body TEXT NOT NULL,
     updated_at REAL)`,
  `CREATE TABLE IF NOT EXISTS commands (
     id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload TEXT NOT NULL,
     created_at REAL NOT NULL, done_at REAL)`,
  `CREATE TABLE IF NOT EXISTS demos (
     match_id INTEGER PRIMARY KEY, status TEXT NOT NULL, size INTEGER, attempts INTEGER NOT NULL DEFAULT 0,
     error TEXT, next_try_at REAL, stored_at REAL, taken_at REAL)`,
  `CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL)`,
];

export const AIM_SCHEMA = [
  `CREATE TABLE IF NOT EXISTS aim_sessions (
     id TEXT PRIMARY KEY, started_at REAL, ended_at REAL, status TEXT, n_events INTEGER,
     summary TEXT, report TEXT, updated_at REAL)`,
  `CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL)`,
];

let ready = null;

export function ensureSchema(db, schema) {
  if (!ready) {
    ready = db.batch(schema.map((s) => db.prepare(s))).catch((e) => {
      ready = null;
      throw e;
    });
  }
  return ready;
}

export const now = () => Date.now() / 1000;

export async function kvGet(db, key) {
  const row = await db.prepare("SELECT value FROM kv WHERE key=?").bind(key).first();
  return row ? JSON.parse(row.value) : null;
}

export function kvPut(db, key, value) {
  return db
    .prepare("INSERT INTO kv(key, value, updated_at) VALUES(?,?,?) " +
             "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at")
    .bind(key, JSON.stringify(value), now());
}
