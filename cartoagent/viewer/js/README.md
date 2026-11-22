# The map widget's JavaScript (for developers)

Users never need this folder: the built file `../static/widget.js` is committed and shipped with the Python
package, and nothing is loaded from a CDN. Come here only to change the widget.

## Files

| File | What it is |
|---|---|
| `src/index.js` | the widget entry (anywidget `render`): sets up the map from the map message; wiring only |
| `src/um.mjs`, `src/style.mjs` | the µm conversion and zoom rule, and the layer styles; imported by `src/index.js` and `src/controls.mjs`, tested with `node --test tests/js/viewer_*.test.mjs` |
| `src/sources.mjs` | the two ways a PMTiles file is read: https byte ranges, or the kernel over the widget's message channel; both count bytes. Every file is named `<map id>/<key or URL>` inside the page, so two maps on one page never read each other's files |
| `src/controls.mjs` | layer switches, opacity sliders, scale bar in µm, the view text; plain page elements |
| `build.mjs` | the build script |
| `package.json`, `package-lock.json` | the three packages, with exact versions |
| `gen/`, `node_modules/` | made by the build and by npm; not tracked |

Built into `../static/`:

| File | What it is |
|---|---|
| `widget.js` | one minified ES module: MapLibre GL JS, its worker and CSS, pmtiles and the sources above (about 1.7 MB) |
| `widget.build.json` | the stamp: package versions, the sha256 of every source file the build read, the sha256 of `widget.js` |
| `THIRD_PARTY_LICENSES.txt` | the licence text of every package inside the bundle |

## Rebuild

After any change in this folder, from the repository root (needs node 18 or newer and npm):

```
npm --prefix cartoagent/viewer/js ci && node cartoagent/viewer/js/build.mjs
```

`npm ci` installs exactly what `package-lock.json` names (it reads the npm registry). The build writes the three
files in `../static/`. Commit the sources and the three built files together. `node build.mjs --out DIR` writes
them into another folder instead.

The build stops, and writes nothing, when a package inside the bundle has no licence text (see Licences below).
To build anyway, for work that is not released, add `--allow-missing-licence`: the licence file then says at its
top that `widget.js` is not for release.

## The check

`.venv/bin/python -m pytest -q tests/test_viewer_package.py` (no node needed) recomputes the sha256 of every file
named in the stamp and of `widget.js`. It fails when a source was edited without a rebuild, or when the bundle was
edited by hand. The stamp lists the files the build read: `build.mjs`, `package.json`, `package-lock.json` and
every file `src/index.js` imports, directly or through another file. A file in `src/` that nothing imports yet is
not in the stamp and does not need a rebuild.

With `CARTOAGENT_JS_BUILD_TESTS=1` the same test file also installs the packages in a temporary copy, builds
there, and compares the result byte for byte with the committed files.

Two builds of the same sources give the same bytes: the build uses no date, no machine name and no folder name.
This was checked on one machine (macOS, arm64, node 25), in two different folders. It has not been checked on
another operating system.

## Versions

| Package | Version | Licence | Role |
|---|---|---|---|
| maplibre-gl | 6.18.0 | BSD-3-Clause | inside the bundle |
| pmtiles | 4.5.0 | BSD-3-Clause | inside the bundle |
| esbuild | 0.28.2 | MIT | build tool only, not shipped |

Versions are exact on purpose (no `^`). To upgrade: change the version in `package.json`, run
`npm --prefix cartoagent/viewer/js install --package-lock-only`, rebuild, and run the browser test
(`CARTOAGENT_BROWSER_TESTS=1`), because two things lean on how MapLibre works inside:

- MapLibre 6 is ESM only (`import * as maplibregl`), and its worker is put inside the bundle as text and handed
  over with `maplibregl.setWorkerUrl(blobUrl)`.
- For orientations with y down the map is mirrored top to bottom with CSS, and pointer positions are corrected
  by replacing `getBoundingClientRect` of MapLibre's canvas and canvas container (`mirrorPointerRect` in
  `src/index.js`). An upgrade that changes how MapLibre reads pointer positions would reverse dragging on a
  mirrored map; the browser test drags one to catch that.

## Licences

`THIRD_PARTY_LICENSES.txt` lists the packages the bundler read and every package those depend on (maplibre-gl
ships already bundled, so the packages inside it are found through its dependency list). The text comes from each
package's licence file, or from the licence section of its README.

pmtiles 4.5.0 (BSD-3-Clause) ships neither, and no copyright line anywhere in its npm package. Its text is kept
in the table `MISSING_LICENCE_TEXT` in `build.mjs` under the name `pmtiles@4.5.0`: the whole `LICENSE` file of
its source repository (github.com/protomaps/PMTiles, main branch, read on 2026-11-15), with its copyright line.
The version is part of the name, so after an upgrade of pmtiles the build stops until the text is looked at
again and entered under the new name. A package without a text is marked `LICENCE TEXT MISSING` in the licence
file, and the file then says `NOT FOR RELEASE` at its top;
`test_every_bundled_package_has_its_licence_text` in `tests/test_viewer_package.py` fails in that state. Do not
edit the licence file by hand: the next build overwrites it and the rebuild test compares it byte for byte.
