import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const walk = (d) => readdirSync(d).flatMap((f) => {
  const p = join(d, f);
  return statSync(p).isDirectory() ? walk(p) : [p];
});

test("each site has the current shared files (run node cloud/sync-shared.mjs)", () => {
  const shared = join(root, "shared", "public");
  for (const f of walk(shared)) {
    for (const site of ["analyzer", "aim"]) {
      const copy = join(root, site, "public", relative(shared, f));
      assert.ok(readFileSync(copy).equals(readFileSync(f)), `${copy} is out of date`);
    }
  }
});
