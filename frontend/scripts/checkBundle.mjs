import { existsSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const LIMITS_KB = { js: 290, css: 62 };

const buildUrl = new URL("../../wikify/public/frontend/", import.meta.url);
const html = readFileSync(new URL("index.html", buildUrl), "utf8");
const firstLoad = [
  ...html.matchAll(/(?:src|href)="[^"]*\/(assets\/[^"]+\.(js|css))"/g),
].map(([, path, type]) => ({ path, type }));

function gzipKb(type) {
  return firstLoad
    .filter((file) => file.type === type)
    .reduce((sum, { path }) => sum + gzipSync(read(path)).length / 1000, 0);
}

// Chunks that Vite makes itself, such as the preload helper, have no source map.
function sourcesOf({ path }) {
  const map = `${path}.map`;
  if (existsSync(new URL(map, buildUrl))) return JSON.parse(read(map)).sources;
  console.log(`No source map, not checked for Mermaid: ${path}`);
  return [];
}

function read(path) {
  return readFileSync(new URL(path, buildUrl), "utf8");
}

function fail(message) {
  console.error(message);
  process.exitCode = 1;
}

for (const [type, limit] of Object.entries(LIMITS_KB)) {
  const size = gzipKb(type);
  const summary = `First-load ${type}: ${size.toFixed(
    1
  )} kB gzip, limit ${limit} kB`;
  if (!size) fail(`No first-load ${type} found in index.html`);
  else if (size > limit)
    fail(`${summary}. Load the new code lazily, or raise the limit.`);
  else console.log(summary);
}

const sources = firstLoad
  .filter((file) => file.type === "js")
  .flatMap(sourcesOf);
if (!sources.length)
  fail("No source maps found, so the check for Mermaid cannot run");
if (
  sources.some((source) => /node_modules\/(mermaid|@mermaid-js)\//.test(source))
) {
  fail("Mermaid is in the first load. Import it with import().");
}
