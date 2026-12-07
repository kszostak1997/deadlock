// Copy the shared page files (cloud/shared/public) into each site's public folder.
// Run after editing anything in shared/: node cloud/sync-shared.mjs
import { cpSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
for (const site of ["analyzer", "aim"]) {
  cpSync(join(here, "shared", "public"), join(here, site, "public"), { recursive: true });
}
console.log("shared files copied into analyzer/public and aim/public");
