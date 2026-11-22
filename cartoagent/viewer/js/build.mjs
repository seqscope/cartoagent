// Builds the map widget: src/index.js and everything it imports -> one minified ES module.
//
//   npm --prefix cartoagent/viewer/js ci && node cartoagent/viewer/js/build.mjs [--out DIR]
//
// Written into DIR (default: ../static, the folder that is committed and shipped as package data):
//   widget.js                  the bundle (MapLibre GL JS, its worker and CSS, pmtiles, our sources)
//   widget.build.json          the stamp: package versions, sha256 of every source file read, sha256 of widget.js
//   THIRD_PARTY_LICENSES.txt   the licence text of every package inside the bundle
// The build stops when a bundled package has no licence text (see MISSING_LICENCE_TEXT below);
// --allow-missing-licence builds anyway and marks the licence file "not for release".
// Nothing here depends on the date, the machine or the folder, so two builds of the same sources give the
// same bytes (tests/test_viewer_package.py checks the stamp always, and a full rebuild when asked).
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import * as esbuild from "esbuild";

const here = dirname(fileURLToPath(import.meta.url));
const argv = process.argv.slice(2);
const outAt = argv.indexOf("--out");
const allowMissingLicence = argv.includes("--allow-missing-licence");
const outDir = outAt >= 0 && argv[outAt + 1] ? resolve(argv[outAt + 1]) : join(here, "../static");

const readJson = (path) => JSON.parse(readFileSync(path, "utf8"));
const sha256 = (path) => createHash("sha256").update(readFileSync(path)).digest("hex");
const fail = (text) => { console.error("build.mjs: " + text); process.exit(1); };

// ---- 1. the installed packages must be the exact versions package.json names -----------------------------
const pkg = readJson(join(here, "package.json"));
const wanted = { ...pkg.dependencies, ...pkg.devDependencies };
const installed = {};
for (const [name, version] of Object.entries(wanted)) {
  if (!/^\d+\.\d+\.\d+$/.test(version)) fail(`package.json must name an exact version of ${name}, not "${version}"`);
  const at = join(here, "node_modules", name, "package.json");
  if (!existsSync(at)) fail(`${name} is not installed. Run: npm --prefix cartoagent/viewer/js ci`);
  installed[name] = readJson(at).version;
  if (installed[name] !== version) fail(`${name} ${installed[name]} is installed but package.json names ${version}. Run: npm --prefix cartoagent/viewer/js ci`);
}

// ---- 2. MapLibre's worker and CSS as text modules (MapLibre 6 is ESM only; index.js hands the worker
//         over with setWorkerUrl and adds the CSS to the page, so nothing is fetched at run time) ----------
const dist = join(here, "node_modules/maplibre-gl/dist");
mkdirSync(join(here, "gen"), { recursive: true });
const asModule = (path) => "export default " + JSON.stringify(readFileSync(path, "utf8")) + ";\n";
writeFileSync(join(here, "gen/worker_src.js"), asModule(join(dist, "maplibre-gl-worker.mjs")));
writeFileSync(join(here, "gen/css_src.js"), asModule(join(dist, "maplibre-gl.css")));

// ---- 3. the bundle ---------------------------------------------------------------------------------------
// Nothing is written into DIR before the licence check of step 5 has passed, so a build that stops leaves the
// three files as they were.
const result = await esbuild.build({
  absWorkingDir: here,
  entryPoints: ["src/index.js"],
  bundle: true,
  format: "esm",
  minify: true,
  legalComments: "none",            // the notices are in THIRD_PARTY_LICENSES.txt, complete
  outfile: join(outDir, "widget.js"),
  metafile: true,
  write: false,
  logLevel: "warning",
});
const bundle = result.outputFiles[0].contents;
const inputs = Object.keys(result.metafile.inputs).map((p) => p.split("\\").join("/")).sort();

// ---- 4. the stamp: our own files the build read, and the result ------------------------------------------
const own = inputs.filter((p) => !p.startsWith("node_modules/") && !p.startsWith("gen/"));
const sources = {};
for (const p of ["build.mjs", "package-lock.json", "package.json", ...own].sort()) sources[p] = sha256(join(here, p));
const stamp = {
  maplibre_gl: installed["maplibre-gl"],
  pmtiles: installed["pmtiles"],
  esbuild: esbuild.version,
  sources,
  bundle_sha256: createHash("sha256").update(bundle).digest("hex"),
};
if (stamp.esbuild !== installed["esbuild"]) fail(`esbuild reports ${stamp.esbuild}, package.json names ${installed["esbuild"]}`);

// ---- 5. licences: every package the bundler read, and every package those are built from ------------------
// maplibre-gl ships already bundled, so the packages inside it (earcut, pbf, ...) do not show up in the
// bundler's list. They are the packages maplibre-gl depends on, so the list is closed over "dependencies".
// That may name a package or two that did not end up in the bundle; too many notices is the safe side.
const packageOf = (input) => {
  const m = /^node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(input);
  return m ? m[1] : null;
};
const names = new Set(inputs.map(packageOf).filter(Boolean));
const queue = [...names];
while (queue.length) {
  const at = join(here, "node_modules", queue.pop(), "package.json");
  for (const dep of Object.keys(readJson(at).dependencies || {})) {
    if (!names.has(dep) && existsSync(join(here, "node_modules", dep, "package.json"))) { names.add(dep); queue.push(dep); }
  }
}
const licenceText = (dir) => {
  const files = readdirSync(dir).filter((f) => /^(licen[sc]e|copying|notice)/i.test(f)).sort();
  if (files.length) return files.map((f) => readFileSync(join(dir, f), "utf8").trim()).join("\n\n");
  const readme = readdirSync(dir).find((f) => /^readme/i.test(f));
  if (readme) {                     // some packages keep the licence in a section of the README
    const m = /^#+\s*licen[sc]e[^\n]*\n([\s\S]*?)(?=^#+\s|(?![\s\S]))/im.exec(readFileSync(join(dir, readme), "utf8"));
    if (m && /copyright/i.test(m[1])) return m[1].trim();
  }
  return null;
};
const repoOf = (p) => {
  const r = typeof p.repository === "string" ? p.repository : (p.repository && p.repository.url) || p.homepage || "";
  return r.replace(/^git\+/, "").replace(/^git:\/\//, "https://").replace(/\.git$/, "");
};
// Licence texts of packages that ship none in their npm package, by "name@version". The text must be the
// package's own licence file with its copyright line, copied from the package's source repository by a person
// (this build never contacts the repository). The version is part of the name on purpose: after an upgrade the
// text has to be looked at again.
//   pmtiles@4.5.0 (BSD-3-Clause) ships no licence file and no copyright line. The text below is the whole
//   LICENSE file of its source repository (github.com/protomaps/PMTiles, main branch, read 2026-11-15).
const MISSING_LICENCE_TEXT = {
  "pmtiles@4.5.0": `The below license (BSD-3) applies to the reference implementations in this repository.

The PMTiles specification itself is public domain, or CC0 where applicable.

Sample tilesets available in this repository are subject to their own license terms.

---

Copyright 2021 Protomaps LLC

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or promote products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
`,
};
const rows = [...names].sort().map((name) => {
  const dir = join(here, "node_modules", name);
  const p = readJson(join(dir, "package.json"));
  const licence = typeof p.license === "string" ? p.license : (p.license && p.license.type) || "not stated";
  const text = licenceText(dir) || (MISSING_LICENCE_TEXT[`${name}@${p.version}`] || "").trim() || null;
  return { name, version: p.version, licence, repo: repoOf(p), text };
});
const without = rows.filter((r) => !r.text).map((r) => `${r.name}@${r.version}`);
if (without.length && !allowMissingLicence) {
  fail(`no licence text for ${without.join(", ")}: the package ships none. Add the full text with its copyright `
    + "line to MISSING_LICENCE_TEXT in build.mjs. To build anyway, for work that is not released, add "
    + "--allow-missing-licence (the licence file then says that widget.js must not be released).");
}
const line = "=".repeat(100);
let out = "Third-party software inside cartoagent/viewer/static/widget.js\n\n"
  + "widget.js is one file built from the packages below (the packages the build read, and the packages those\n"
  + "are built from). Each keeps its own licence, given here in full. This file is written by\n"
  + "cartoagent/viewer/js/build.mjs; do not edit it by hand.\n\n";
if (without.length) {
  out += `NOT FOR RELEASE: the licence text of ${without.join(", ")} is missing below. widget.js must not be\n`
    + "given to anyone outside the project until it is added (MISSING_LICENCE_TEXT in build.mjs) and the bundle\n"
    + "is rebuilt.\n\n";
}
out += rows.map((r) => `  ${r.name} ${r.version}  (${r.licence})`).join("\n") + "\n";
for (const r of rows) {
  out += `\n${line}\n${r.name} ${r.version}\nLicence: ${r.licence}\n` + (r.repo ? `Source: ${r.repo}\n` : "") + `${line}\n\n`;
  out += (r.text || `LICENCE TEXT MISSING. This package ships no licence file. Its package.json states the licence as ${r.licence}; `
    + "the full text and the copyright notice are in the package's source repository named above.") + "\n";
}
mkdirSync(outDir, { recursive: true });
writeFileSync(join(outDir, "widget.js"), bundle);
writeFileSync(join(outDir, "widget.build.json"), JSON.stringify(stamp, null, 2) + "\n");
writeFileSync(join(outDir, "THIRD_PARTY_LICENSES.txt"), out);

const size = bundle.length;
console.log(`widget.js ${size} bytes, sha256 ${stamp.bundle_sha256}`);
console.log(`sources read: ${own.join(", ")}`);
console.log(`licences: ${rows.length} packages` + (without.length ? ` (NOT FOR RELEASE, licence text missing: ${without.join(", ")})` : ""));
console.log(`written to ${outDir}`);
