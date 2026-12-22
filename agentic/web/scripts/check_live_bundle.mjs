import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";

const dir = process.argv[2];
if (!dir) {
  console.error("Pass the built live console directory.");
  process.exit(1);
}

const recordings = JSON.parse(readFileSync(new URL("../src/mocks/fixtures/threads.json", import.meta.url), "utf8"));
const ids = recordings.threads.map(({ summary }) => summary.thread_id);
const marker = recordings.recorded.source;
const failures = [];

function scan(folder) {
  for (const entry of readdirSync(folder, { withFileTypes: true })) {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) {
      scan(path);
      continue;
    }
    const contents = readFileSync(path);
    const recorded = ids.find((id) => contents.includes(`"${id}"`) || contents.includes(`'${id}'`));
    if (recorded || contents.includes(marker) || contents.includes("Sample data") ||
        /(?:fixture|backend)[.-]/i.test(entry.name)) {
      failures.push(relative(dir, path));
    }
  }
}

if (!readdirSync(dir).includes("index.html")) {
  console.error("The build directory must contain index.html.");
  process.exit(1);
}
scan(dir);
if (failures.length) {
  console.error(`Recorded sample content found in ${failures.join(", ")}.`);
  process.exit(1);
}
console.log("No recorded sample content found.");
