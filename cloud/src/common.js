// Shared by both Workers: JSON responses, site password, agent token, request routing.
export const json = (data, status = 200) =>
  new Response(JSON.stringify(data), {
    status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
export const bad = (msg, status = 400) => json({ error: msg }, status);

function timingSafeEqual(a, b) {
  const x = new TextEncoder().encode(a), y = new TextEncoder().encode(b);
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

export function siteAuthorized(req, env) {
  if (!env.SITE_PASSWORD) return true;
  const h = req.headers.get("authorization") || "";
  if (!h.toLowerCase().startsWith("basic ")) return false;
  try {
    const given = atob(h.slice(6)).split(":").slice(1).join(":");
    return timingSafeEqual(given, env.SITE_PASSWORD);
  } catch { return false; }
}

export function agentAuthorized(req, env) {
  const h = req.headers.get("authorization") || "";
  return !!env.AGENT_TOKEN && h.startsWith("Bearer ") && timingSafeEqual(h.slice(7), env.AGENT_TOKEN);
}

export const parseJSON = (s) => (s == null ? null : JSON.parse(s));


export function siteLinks(env) {
  return { analyzer: env.ANALYZER_URL || null, aim: env.AIM_URL || null,
           top_matches: env.TOP_MATCHES_URL || null };
}

// The fetch handler both Workers use: health, agent API (token), site API (password), pages.
export function makeFetch({ ensure, siteApi, agentApi }) {
  return async function fetchHandler(req, env, ctx) {
    const url = new URL(req.url);
    if (url.pathname === "/healthz") return json({ ok: true });
    if (url.pathname.startsWith("/api/agent/")) {
      if (!agentAuthorized(req, env)) return bad("bad or missing agent token", 401);
      await ensure(env.DB);
      return agentApi(req, env, url, ctx);
    }
    if (!siteAuthorized(req, env)) {
      return new Response("Password required", {
        status: 401, headers: { "WWW-Authenticate": 'Basic realm="deadlock"' },
      });
    }
    if (url.pathname.startsWith("/api/")) {
      // JSON only: a plain cross-site form can't send it, which stops CSRF on the POSTs.
      if (req.method === "POST" && !(req.headers.get("content-type") || "").includes("application/json"))
        return bad("expected application/json", 415);
      await ensure(env.DB);
      try {
        return await siteApi(req, env, url, ctx);
      } catch (e) {
        console.log(e.stack || String(e));
        return bad("server error", 500);
      }
    }
    return env.ASSETS.fetch(req);
  };
}
