import assert from "node:assert/strict";
import test from "node:test";

import { newMatches, parseHistory, replayUrl } from "../src/ingest.js";
import { parsePlayerInput } from "../src/steam.js";

test("parsePlayerInput matches the Python version", () => {
  assert.equal(parsePlayerInput("https://steamcommunity.com/profiles/76561198066352413"), 106086685);
  assert.equal(parsePlayerInput("76561198066352413"), 106086685);
  assert.equal(parsePlayerInput("[U:1:106086685]"), 106086685);
  assert.equal(parsePlayerInput("106086685"), 106086685);
  assert.equal(parsePlayerInput("https://statlocker.gg/profile/106086685/matches"), 106086685);
  assert.equal(parsePlayerInput("some name"), null);
});

test("parseHistory reads result and fields", () => {
  const h = parseHistory([{ match_id: 5, start_time: 100, match_duration_s: 1800, hero_id: 7,
    player_team: 1, match_result: 1, player_kills: 3 }]);
  assert.deepEqual([h[0].match_id, h[0].result, h[0].kills, h[0].duration_s], [5, "win", 3, 1800]);
  assert.throws(() => parseHistory({ nope: 1 }));
});

test("newMatches backfills 5 on first check, then everything new", () => {
  const hist = Array.from({ length: 8 }, (_, i) => ({ match_id: i, start_time: 1000 + i }));
  const p = { added_at: 2000, last_checked_at: null };
  assert.deepEqual(newMatches(hist, new Set(), p).map((h) => h.match_id), [7, 6, 5, 4, 3]);
  const later = { added_at: 2000, last_checked_at: 3000 };
  assert.deepEqual(newMatches(hist, new Set([7, 6, 5, 4, 3]), later).map((h) => h.match_id), [2, 1, 0]);
  const old = { added_at: 1e9, last_checked_at: 1 };
  assert.equal(newMatches(hist, new Set(), old).length, 0);   // older than 3 days before adding
});

test("replayUrl prefers demo_url", () => {
  assert.equal(replayUrl({ demo_url: "http://x/1.dem.bz2" }, 1), "http://x/1.dem.bz2");
  assert.equal(replayUrl({ cluster_id: 3, replay_salt: 9 }, 42), "http://replay3.valve.net/1422450/42_9.dem.bz2");
  assert.throws(() => replayUrl({}, 1));
});
