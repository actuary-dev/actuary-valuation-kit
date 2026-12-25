/** Write the recorded sample as JSON in src/mocks/fixtures, which git ignores. The repository keeps
 * it compressed in src/mocks/recordings. Runs before every script and config that reads it. */
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";

const recordings = new URL("../src/mocks/recordings/", import.meta.url);
const fixtures = new URL("../src/mocks/fixtures/", import.meta.url);

if (!existsSync(recordings)) {
  console.error("The recorded sample is missing. Restore it: git checkout -- agentic/web/src/mocks/recordings");
  process.exit(1);
}
mkdirSync(fixtures, { recursive: true });
for (const name of readdirSync(recordings).filter((name) => name.endsWith(".json.gz"))) {
  const target = new URL(name.slice(0, -3), fixtures);
  const recorded = gunzipSync(readFileSync(new URL(name, recordings)));
  if (existsSync(target) && readFileSync(target).equals(recorded)) continue;
  // Several commands may start at once: none may read a half-written file.
  const written = new URL(`${name}.${process.pid}`, fixtures);
  writeFileSync(written, recorded);
  renameSync(written, target);
}
