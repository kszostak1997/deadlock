// Turn what someone pasted into a Steam account id (SteamID3). Mirrors
// replaycoach.deadlock.api.parse_player_input.
export const STEAMID64_BASE = 76561197960265728n;

const PROFILE = /steamcommunity\.com\/profiles\/(\d{17})/;
const STEAM3 = /^\[?U:1:(\d+)\]?$/i;
const SITE = /(?:statlocker\.gg|deadlock-api\.com|tracklock\.gg|mobalytics\.gg)\S*?\/(\d{5,17})(?:\D|$)/;

function fromNumber(s) {
  const n = BigInt(s);
  return Number(n >= STEAMID64_BASE ? n - STEAMID64_BASE : n);
}

export function parsePlayerInput(text) {
  const t = String(text || "").trim();
  let m;
  if ((m = PROFILE.exec(t))) return fromNumber(m[1]);
  if ((m = STEAM3.exec(t))) return Number(m[1]);
  if ((m = SITE.exec(t))) return fromNumber(m[1]);
  if (/^\d+$/.test(t)) return fromNumber(t);
  return null;
}
