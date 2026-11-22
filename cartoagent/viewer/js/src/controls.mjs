// The controls around the map, as plain page elements (no framework): one switch and one opacity slider per
// layer, the scale bar in tissue µm, the line of text that gives the current view, and the lines of notes and
// errors. All of them sit outside MapLibre's own element, so they are never mirrored with the map.

import { scaleBar as chooseBar } from "./um.mjs";

const CSS = `
.cartoagent-map { font: 12px/1.4 system-ui, sans-serif; color: var(--jp-ui-font-color1, #222); overflow-x: auto; }
.cartoagent-map-box { position: relative; overflow: hidden; }
.cartoagent-map-gl { position: absolute; left: 0; top: 0; width: 100%; height: 100%; }
.cartoagent-map-panel { position: absolute; right: 6px; top: 6px; padding: 4px 6px; border-radius: 4px;
  background: rgba(255, 255, 255, 0.88); color: #222; max-width: 60%; }
.cartoagent-map-panel label { display: flex; align-items: center; gap: 4px; white-space: nowrap; }
.cartoagent-map-panel input[type=range] { width: 70px; margin: 0 0 0 auto; }
.cartoagent-map-scale { position: absolute; left: 8px; bottom: 8px; padding: 1px 4px 2px; color: #fff;
  text-shadow: 0 0 2px #000, 0 0 2px #000; border-bottom: 3px solid #fff; box-shadow: 0 1px 0 #000;
  text-align: center; white-space: nowrap; box-sizing: border-box; }
.cartoagent-map-view { display: flex; align-items: center; gap: 6px; padding: 4px 0 0; font-family: monospace; }
.cartoagent-map-view span { white-space: pre-wrap; }
.cartoagent-map-view button { font: inherit; cursor: pointer; }
.cartoagent-map-note { padding: 2px 0 0; opacity: 0.8; }
.cartoagent-map-error { padding: 2px 0 0; color: #b00020; }
`;

// Added once per page (this file is loaded once for every widget object).
export function addControlCss() {
  if (document.getElementById("cartoagent-map-controls-css")) return;
  const st = document.createElement("style");
  st.id = "cartoagent-map-controls-css";
  st.textContent = CSS;
  document.head.appendChild(st);
}

function el(tag, className, parent, text) {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = text;
  if (parent) parent.appendChild(e);
  return e;
}

// One row per layer, the top layer first. `onVisible(id, bool)` and `onOpacity(id, 0..1)` are called when the
// user changes a control. What the user sets lives in the browser only.
export function layerPanel(parent, layers, { onVisible, onOpacity }) {
  const panel = el("div", "cartoagent-map-panel", parent);
  const rows = {};
  for (const L of [...layers].reverse()) {
    const row = el("label", null, panel);
    const box = el("input", null, row);
    box.type = "checkbox";
    box.checked = L.visible !== false;
    box.dataset.layer = L.id;
    el("span", null, row, L.label || L.id);
    const slider = el("input", null, row);
    slider.type = "range";
    slider.min = "0"; slider.max = "1"; slider.step = "0.05";
    slider.value = String(L.opacity ?? 1);
    slider.dataset.layer = L.id;
    slider.title = "opacity";
    box.addEventListener("change", () => onVisible(L.id, box.checked));
    slider.addEventListener("input", () => onOpacity(L.id, Number(slider.value)));
    rows[L.id] = { row, box, slider };
  }
  return { panel, rows, disable(id, why) { const r = rows[id]; if (r) { r.box.checked = false; r.box.disabled = true; r.slider.disabled = true; r.row.title = why || ""; } } };
}

// A bar of about 100 screen pixels, labelled in tissue µm (the choice and the wording are um.mjs scaleBar).
// `umPerPx` is in Catalog µm per screen pixel; for an expansion assay the tissue length is the Catalog length
// divided by the Expansion factor.
export function scaleBar(parent) {
  const bar = el("div", "cartoagent-map-scale", parent);
  return {
    bar,
    update(umPerPx, expansion = 1) {
      let chosen;
      try { chosen = chooseBar(umPerPx, expansion, 100); } catch { bar.style.display = "none"; return; }
      bar.style.display = "";
      bar.style.width = `${chosen.px}px`;
      bar.textContent = chosen.label;
      bar.dataset.um = String(chosen.um);
    },
  };
}

// The current view as text, with a button that copies it.
export function viewLine(parent) {
  const row = el("div", "cartoagent-map-view", parent);
  const text = el("span", null, row, "");
  const button = el("button", null, row, "copy");
  button.type = "button";
  button.title = "copy the view";
  button.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(text.textContent); button.textContent = "copied"; }
    catch { button.textContent = "select the text to copy"; }
    setTimeout(() => { button.textContent = "copy"; }, 1500);
  });
  return { row, set(t) { text.textContent = t; }, get() { return text.textContent; } };
}

// How much the map has read so far, as one line under the view text. `stats` is the counter of sources.mjs.
export function bytesLine(parent) {
  const line = el("div", "cartoagent-map-note cartoagent-map-bytes", parent, "");
  const size = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${(n / 1e3).toFixed(0)} kB`);
  return {
    line,
    set(stats) {
      const parts = [];
      if (stats.http_requests) parts.push(`${size(stats.http_bytes)} from the network in ${stats.http_requests} requests`);
      if (stats.channel_requests) parts.push(`${size(stats.channel_bytes)} from local files in ${stats.channel_requests} requests`);
      line.textContent = parts.length ? `data read: ${parts.join(", ")}` : "";
    },
  };
}

// Lines under the map: notes from Python (what was left out and why) and errors found in the browser.
export function messageLines(parent) {
  const box = el("div", null, parent);
  return {
    note(text) { el("div", "cartoagent-map-note", box, text); },
    error(text) { const line = el("div", "cartoagent-map-error", box, text); return { set(t) { line.textContent = t; } }; },
  };
}
