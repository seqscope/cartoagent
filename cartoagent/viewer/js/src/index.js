// The map widget (anywidget entry). Wiring only: it reads the "map message" that Python made from a view
// description, sets up MapLibre GL JS with the PMTiles sources, and adds the controls. The layer styles come
// from style.mjs and every µm number from um.mjs; neither is repeated here.
//
// Values of the widget model:
//   message    read    the map message: frame_lonlat, bearing, mirror, box, um_per_px, expansion, background,
//                      layers, notes
//   height     read    wanted height of the map in screen pixels; 0 = the pixel size of the static image
//   status     written {loaded, errors, headers, tile_px, bytes, mirror, bearing, box, um_per_px}: what was
//                      read, for tests and messages
//   view_text  written the current view as text (--bbox ... in µm)
//
// Step A draws raster basemaps, cell outlines as lines in one colour, and outline files (ROIs, Tissue sections,
// domains). Nothing is coloured by label and there is no legend yet.
import * as maplibregl from "maplibre-gl";
import { Protocol } from "pmtiles";
import WORKER_SRC from "../gen/worker_src.js";
import CSS_SRC from "../gen/css_src.js";
import { newStats, openSource, rasterTilePx } from "./sources.mjs";
import { addControlCss, bytesLine, layerPanel, messageLines, scaleBar, viewLine } from "./controls.mjs";
import { buildStyle, headerSummary, readsTiles, tileTypeName } from "./style.mjs";
import { camera, lonLatToUm, mirrorY, umPerPx, umToLonLat, viewText } from "./um.mjs";

const MAX_BOX_PX = 2000;              // the map is never drawn larger than this, in either direction
const TURNED_NOTE = "   (turned view: this box is the frame the static image is drawn from; the map also "
  + "shows what lies around its corners)";

// The browser loads this file once for every widget object, so two maps made by two `show_map` calls each have
// their own copy of everything here (their own MapLibre and their own table of opened files), while one widget
// shown twice shares one copy. What must be one per page is therefore kept on the page itself: the count that
// gives every drawn map its own id, and the style sheets.
let protocol = null;
function nextMapId() {
  globalThis.__cartoagentMapCount = (globalThis.__cartoagentMapCount || 0) + 1;
  return "m" + globalThis.__cartoagentMapCount;
}
function addCssOnce(id, text) {
  if (document.getElementById(id)) return;
  const st = document.createElement("style");
  st.id = id;
  st.textContent = text;
  document.head.appendChild(st);
}
function setupOnce() {
  if (protocol) return;
  // MapLibre 6 is ESM only and cannot load its worker by itself from inside a bundle: hand it over as a blob.
  maplibregl.setWorkerUrl(URL.createObjectURL(new Blob([WORKER_SRC], { type: "text/javascript" })));
  protocol = new Protocol();
  maplibregl.addProtocol("pmtiles", protocol.tile);
  addCssOnce("cartoagent-map-maplibre-css", CSS_SRC);
  addControlCss();
}

// MapLibre cannot mirror, so for orientations with y down its whole element is flipped with CSS. MapLibre
// works out every pointer position (mouse, wheel, touch) from the bounding rectangle of its canvas and of its
// canvas container; a rectangle whose top is the real bottom and whose height is negative makes those
// positions come out mirrored back. This leans on how maplibre-gl 6.18 computes positions, which is why the
// version is exact in package.json and the browser test drags a mirrored map.
function mirrorPointerRect(el) {
  const orig = el.getBoundingClientRect.bind(el);
  el.getBoundingClientRect = () => {
    const r = orig();
    return { left: r.left, right: r.right, x: r.x, width: r.width, top: r.bottom, bottom: r.top, y: r.bottom, height: -r.height };
  };
}

// The width of the cell output in screen pixels (0 when it cannot be told). The element may not be laid out
// yet when the widget is drawn, so this waits a few moments for it.
async function widthOf(el) {
  for (let i = 0; i < 12 && !(el.clientWidth > 0); i++) await new Promise((r) => setTimeout(r, 16));
  return el.clientWidth || 0;
}

// The pixel size of the map and the µm per pixel of its first view. The map has the pixel size of the static
// image (message field `box`) and its µm per pixel (`um_per_px`), so both drawings show the same frame at the
// same scale. It is drawn smaller, with the frame still filling it exactly, when a height is asked for, when
// the cell is narrower than the static image, or when the static image is larger than MAX_BOX_PX; it is never
// enlarged beyond a height that was asked for.
function firstBox(msg, height, available) {
  let w, h;
  if (msg.box && msg.box[0] > 0 && msg.box[1] > 0) [w, h] = msg.box;
  else { h = height > 0 ? height : 480; w = h * (msg.aspect > 0 ? msg.aspect : 4 / 3); }
  let k = height > 0 ? height / h : 1;
  if (available > 0 && w * k > available) k = available / w;
  k = Math.min(k, MAX_BOX_PX / w, MAX_BOX_PX / h);
  const box = [Math.max(1, Math.round(w * k)), Math.max(1, Math.round(h * k))];
  return { box, shrink: k, staticUmPerPx: msg.um_per_px > 0 ? msg.um_per_px / k : undefined };
}

async function render({ model, el }) {
  setupOnce();
  const msg = model.get("message") || {};
  const stats = newStats();
  el.classList.add("cartoagent-map");
  const first = firstBox(msg, model.get("height") || 0, await widthOf(el));
  const [boxW, boxH] = first.box;
  const cam = camera(msg, boxW, boxH, first.staticUmPerPx);
  const status = { loaded: false, errors: [], headers: {}, tile_px: {}, bytes: stats, mirror: !!msg.mirror,
    bearing: cam.bearing, box: first.box, um_per_px: cam.umPerPx };
  const counts = { status_sent: 0, error_lines: 0 };     // for the browser test
  let gone = false;
  const push = () => {
    if (gone) return;
    counts.status_sent += 1;
    model.set("status", JSON.parse(JSON.stringify(status)));
    model.save_changes();
  };

  const box = document.createElement("div");
  box.className = "cartoagent-map-box";
  box.style.cssText = `width:${boxW}px;height:${boxH}px;background:${msg.background || "#000"}`;
  el.appendChild(box);
  const mapDiv = document.createElement("div");          // MapLibre's own element; the only thing that is flipped
  mapDiv.className = "cartoagent-map-gl";
  box.appendChild(mapDiv);
  const bar = scaleBar(box);
  const view = viewLine(el);
  const bytes = bytesLine(el);
  const lines = messageLines(el);
  const notesShown = new Set();
  const note = (text) => { if (!notesShown.has(text)) { notesShown.add(text); lines.note(text); } };
  for (const text of msg.notes || []) note(text);
  if (first.shrink < 0.999) note(`the map is drawn at ${Math.round(first.shrink * 100)}% of the size of the static image, so that it fits`);

  // One line per layer (or per text, for an error that names no layer). A layer whose tiles keep failing gives
  // one failure per tile and again on every pan: those are counted on the same line, and the status is sent to
  // the kernel only when a new line appears.
  const labelOf = (id) => { const L = (msg.layers || []).find((l) => l.id === id); return L ? L.label || L.id : null; };
  const shown = new Map();                               // layer id or text -> {text, n, line}
  const fail = (text, layerId = null) => {
    const label = layerId && labelOf(layerId);
    const key = label ? "layer:" + layerId : "text:" + text;
    const seen = shown.get(key);
    if (seen) {
      seen.n += 1;
      seen.line.set(`${seen.text} (${seen.n} ${label ? "errors on this layer; the first is shown" : "times"})`);
      return;
    }
    const full = label && !text.startsWith("layer '") ? `layer '${label}': ${text}` : text;
    shown.set(key, { text: full, n: 1, line: lines.error(full) });
    counts.error_lines += 1;
    status.errors.push(full);
    push();
  };

  const home = { center: cam.center, zoom: cam.zoom, bearing: cam.bearing };
  const map = new maplibregl.Map({
    container: mapDiv,
    style: buildStyle({ background: msg.background, layers: [] }).style,
    ...home,
    minZoom: 0, maxZoom: 24,
    renderWorldCopies: false, attributionControl: false,
    // the orientation comes from the view description: no turning or tilting by hand; the arrow keys would
    // move a mirrored map the wrong way
    dragRotate: false, pitchWithRotate: false, touchPitch: false, keyboard: false,
    fadeDuration: 0,
  });
  map.touchZoomRotate.disableRotation();
  if (msg.max_bounds) map.setMaxBounds(msg.max_bounds);
  if (msg.mirror) {
    mapDiv.style.transform = "scaleY(-1)";
    mirrorPointerRect(map.getCanvasContainer());
    mirrorPointerRect(map.getCanvas());
  }

  // µm under a point of the box given in screen pixels, as the user sees it: undo the mirror first
  const W = () => box.clientWidth, H = () => box.clientHeight;
  const umAt = (sx, sy) => { const p = map.unproject([sx, mirrorY(sy, H(), msg.mirror)]); return lonLatToUm(p.lng, p.lat); };
  const screenOf = (x, y) => { const p = map.project(umToLonLat(x, y)); return [p.x, mirrorY(p.y, H(), msg.mirror)]; };

  // The text of the view. For the exact orientations (no turn or a quarter turn) the box is the upright box
  // around what is visible, which is the frame of a static image of the same view. At any other angle the
  // upright box around what is visible would be larger than that frame, and a draw command given it would make
  // a larger picture. So there the text gives the frame itself: the frame of the description, moved to the
  // middle of the view and scaled with the zoom. A draw command with this box, this µm per pixel and the same
  // orientation gives the picture the map shows.
  const quarter = Math.abs(cam.bearing / 90 - Math.round(cam.bearing / 90)) < 1e-9;
  const frameUm = (msg.frame_lonlat || []).map(([lon, lat]) => lonLatToUm(lon, lat));
  const span = (i) => Math.max(...frameUm.map((c) => c[i])) - Math.min(...frameUm.map((c) => c[i]));
  const frameSize = [span(0), span(1)];
  const currentText = () => {
    const now = umPerPx(map.getZoom());
    const centre = umAt(W() / 2, H() / 2);
    let corners;
    if (quarter) corners = [[0, 0], [W(), 0], [W(), H()], [0, H()]].map(([x, y]) => umAt(x, y));
    else {
      const k = now / cam.umPerPx / 2;
      corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([sx, sy]) => [centre[0] + sx * frameSize[0] * k, centre[1] + sy * frameSize[1] * k]);
    }
    return viewText(corners, centre, now) + (quarter ? "" : TURNED_NOTE);
  };
  const refresh = () => { view.set(currentText()); bar.update(umPerPx(map.getZoom()), msg.expansion || 1); };
  const sendView = () => { if (gone) return; refresh(); model.set("view_text", view.get()); model.save_changes(); };
  map.on("move", refresh);
  map.on("moveend", sendView);

  const drawn = {};                                      // layer id -> its row of buildStyle, for the drawn layers
  const mapId = nextMapId();                             // names this map's files, so two maps never share one
  const opened = [];                                     // names of this map's files in the page's protocol
  const panel = layerPanel(box, msg.layers || [], {
    onVisible: (id, on) => { for (const s of (drawn[id] || {}).styleLayers || []) map.setLayoutProperty(s, "visibility", on ? "visible" : "none"); },
    onOpacity: (id, value) => { for (const s of (drawn[id] || {}).styleLayers || []) map.setPaintProperty(s, drawn[id].opacityProperty, value); },
  });

  // Reads the header of the file of one layer (and its metadata or the size of one tile); null when it failed.
  async function readHeader(L) {
    try {
      const { key, pm } = openSource(L.source, model, stats, L.max_request_bytes, mapId);
      protocol.add(pm);
      opened.push(key);
      const header = await pm.getHeader();
      const type = tileTypeName(header.tileType);
      const metadata = L.kind === "cells" && type === "mvt" ? await pm.getMetadata() : null;
      const px = L.kind === "raster" && type !== "mvt" && type !== "unknown" ? await rasterTilePx(pm, header) : null;
      const summary = headerSummary(header, metadata, px);
      status.headers[L.id] = { tile_type: summary.tileType, min_zoom: summary.minZoom, max_zoom: summary.maxZoom,
        bounds: summary.bounds, source_layer: summary.vectorLayers[0] || null };
      if (px) status.tile_px[L.id] = px;
      return { key, summary };
    } catch (e) {
      fail(String((e && e.message) || e), L.id);
      return null;
    }
  }

  const hook = { id: mapId, map, box, message: msg, status, counts, drawn, umAt, screenOf, viewText: currentText, ready: false,
    reset: () => map.jumpTo(home),
    idle: () => new Promise((res) => {
      if (map.loaded() && !map.isMoving() && map.areTilesLoaded()) { map.once("render", () => res(true)); map.triggerRepaint(); }
      else map.once("idle", () => res(true));
    }) };
  (globalThis.__cartoagentMaps = globalThis.__cartoagentMaps || []).push(hook);   // for the browser test
  map.on("error", (e) => fail(String((e && e.error && e.error.message) || e), e && e.sourceId));

  let sentBytes = -1;
  map.on("idle", () => {                                 // what was read so far, on the page and for Python
    bytes.set(stats);
    const total = stats.http_bytes + stats.channel_bytes;
    if (status.loaded && total !== sentBytes) { sentBytes = total; push(); }
  });

  map.on("load", async () => {
    const all = msg.layers || [];
    const read = {};
    await Promise.all(all.filter(readsTiles).map(async (L) => { read[L.id] = await readHeader(L); }));
    if (gone) return;
    // the layers whose file could be opened, each under the name its file has in this map; a layer that failed
    // is left out, alone
    const headers = {};
    const layers = [];
    for (const L of all) {
      if (!readsTiles(L)) { layers.push(L); continue; }
      if (!read[L.id]) continue;
      headers[L.id] = read[L.id].summary;
      layers.push({ ...L, source: { key: read[L.id].key } });
    }
    const built = buildStyle({ ...msg, layers }, headers);
    for (const e of built.errors) fail(e.message, e.id);
    for (const row of built.layers) {
      try {
        map.addSource(row.id, built.style.sources[row.id]);
        for (const layer of built.style.layers) if (row.styleLayers.includes(layer.id)) map.addLayer(layer);
        drawn[row.id] = row;
      } catch (e) { fail(String((e && e.message) || e), row.id); }
    }
    for (const L of all) if (!drawn[L.id]) panel.disable(L.id, `${L.label || L.id} is not shown; the reason is under the map`);
    for (const text of built.notes) note(text);
    map.once("idle", () => { status.loaded = true; hook.ready = true; bytes.set(stats); sentBytes = stats.http_bytes + stats.channel_bytes; push(); sendView(); });
    map.triggerRepaint();
  });
  refresh();

  return () => {
    gone = true;
    const maps = globalThis.__cartoagentMaps || [];
    const at = maps.indexOf(hook);
    if (at >= 0) maps.splice(at, 1);
    map.remove();
    for (const name of opened) protocol.tiles.delete(name);
  };
}

export default { render };
