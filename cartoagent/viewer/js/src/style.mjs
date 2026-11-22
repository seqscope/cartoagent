// The MapLibre style of the interactive map (ADR 0016), built from the map message and the PMTiles headers.
// Pure functions: no DOM, no MapLibre, no network, so node can test them (tests/js/viewer_style.test.mjs).
//
// Step A draws three kinds of layer: a raster basemap, cell outlines (one line layer in one colour: no fill and
// no colour by label), and outlines of ROIs, Tissue sections or domains sent as GeoJSON. Each kind has one
// function in KINDS; steps B and C add kinds there.
//
// buildStyle(message, headers) -> { style, layers, errors, notes }
//   headers  { <layer id>: summary }, one per layer that reads tiles, made with headerSummary() from what the
//            pmtiles library returned. A layer whose header could not be read has no entry.
//   style    a MapLibre style (version 8): a background, then the layers of the message, bottom to top.
//   layers   one row per drawn layer, for the switches and sliders: { id, kind, label, visible, opacity,
//            styleLayers: [ids], opacityProperty }.
//   errors   [{ id, message }]: layers left out, each with one line saying why. Other layers are still drawn.
//   notes    lines to show under the map.

import { lineWidthExpression } from './um.mjs';

export const DEFAULT_BACKGROUND = '#000000';
export const DEFAULT_LINE_COLOR = '#ffffff';
export const DEFAULT_TILE_PX = 512;
export const RESERVED_KINDS = ['factors', 'hex', 'genes', 'molecules'];
// The line under the map when the description colours the cells (fill, or edges in the fill colour).
export const CELL_COLOURS_NOTE = 'cell colours are shown in the static image only';

// The tile types of a PMTiles header (the numbers of the PMTiles format, version 3).
const TILE_TYPES = { 0: 'unknown', 1: 'mvt', 2: 'png', 3: 'jpeg', 4: 'webp', 5: 'avif' };
const IMAGE_TYPES = ['png', 'jpeg', 'webp', 'avif'];

export function tileTypeName(value) {
  if (typeof value === 'number') return TILE_TYPES[value] || 'unknown';
  const t = String(value || '').toLowerCase();
  if (t === 'jpg') return 'jpeg';
  if (t === 'pbf' || t === 'vector') return 'mvt';
  return t || 'unknown';
}

function tilesInWords(type) {
  if (type === 'mvt') return 'vector tiles';
  if (IMAGE_TYPES.includes(type)) return 'image tiles (' + type + ')';
  return 'tiles of an unknown type';
}

// What buildStyle needs from one PMTiles file: the header and metadata as the pmtiles library returns them
// (getHeader(), getMetadata()), and for a raster the pixel width of one decoded tile (0 or null when not read).
export function headerSummary(header, metadata, tilePx) {
  const h = header || {};
  const names = ((metadata && metadata.vector_layers) || []).map((v) => v && v.id).filter((v) => v != null);
  const hasBounds = [h.minLon, h.minLat, h.maxLon, h.maxLat].every((v) => Number.isFinite(v)) &&
    h.maxLon > h.minLon && h.maxLat > h.minLat;
  return {
    tileType: tileTypeName(h.tileType),
    minZoom: h.minZoom,
    maxZoom: h.maxZoom,
    bounds: hasBounds ? [h.minLon, h.minLat, h.maxLon, h.maxLat] : null,
    vectorLayers: names.map(String),
    tilePx: tilePx || null,
  };
}

// The address MapLibre is given for a tile source: the https URL, or the short key of a local file that is read
// over the map's own channel. Null when the layer has neither.
export function sourceAddress(source) {
  const ref = source && (source.url || source.key);
  return ref ? 'pmtiles://' + ref : null;
}

function name(layer) {
  return "layer '" + (layer.label || layer.id) + "'";
}

function fail(message) {
  return { error: message };
}

function tileSource(layer, header, type) {
  const src = { type, url: sourceAddress(layer.source) };
  if (Number.isFinite(header.minZoom)) src.minzoom = header.minZoom;
  if (Number.isFinite(header.maxZoom)) src.maxzoom = header.maxZoom;
  if (header.bounds) src.bounds = header.bounds;
  return src;
}

function common(layer) {
  const out = { id: layer.id, source: layer.id, layout: { visibility: layer.visible === false ? 'none' : 'visible' } };
  if (Number.isFinite(layer.min_show_zoom)) out.minzoom = layer.min_show_zoom;
  return out;
}

function opacity(layer) {
  const v = layer.opacity == null ? 1 : Number(layer.opacity);
  return Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 1;
}

function needsTiles(layer, header) {
  if (!sourceAddress(layer.source)) return name(layer) + ': the map message names no file for it';
  if (!header) return name(layer) + ': the header of its file could not be read';
  return null;
}

function rasterKind(layer, header) {
  const missing = needsTiles(layer, header);
  if (missing) return fail(missing);
  const type = tileTypeName(header.tileType);
  if (!IMAGE_TYPES.includes(type)) {
    return fail(name(layer) + ': an image layer was asked for, but its file holds ' + tilesInWords(type));
  }
  const notes = [];
  const source = tileSource(layer, header, 'raster');
  source.tileSize = header.tilePx || DEFAULT_TILE_PX;
  if (!header.tilePx) {
    notes.push(name(layer) + ': the tile size could not be read, ' + DEFAULT_TILE_PX +
      ' pixels is assumed (the picture may be one zoom level too coarse or too fine, never shifted)');
  }
  const paint = layer.paint || {};
  return {
    source,
    notes,
    opacityProperty: 'raster-opacity',
    layers: [{
      ...common(layer),
      type: 'raster',
      paint: {
        'raster-opacity': opacity(layer),
        'raster-fade-duration': 0,
        'raster-resampling': paint.resample === 'nearest' ? 'nearest' : 'linear',
      },
    }],
  };
}

// Step A: outlines only, as one line layer in one colour. The description's fill, colour table and "edges: fill"
// belong to the static image until step B; one line under the map says so.
function cellsKind(layer, header) {
  const missing = needsTiles(layer, header);
  if (missing) return fail(missing);
  const type = tileTypeName(header.tileType);
  if (type !== 'mvt') {
    return fail(name(layer) + ': cell outlines were asked for, but its file holds ' + tilesInWords(type));
  }
  const names = header.vectorLayers || [];
  if (!names.length) return fail(name(layer) + ': its file does not say what its vector layer is called');
  const notes = [];
  if (names.length > 1) {
    notes.push(name(layer) + ": its file has " + names.length + " vector layers; '" + names[0] + "' is shown");
  }
  const paint = layer.paint || {};
  if (paint.edges === 'fill' || paint.fill === true) notes.push(CELL_COLOURS_NOTE);
  const color = typeof paint.edges === 'string' && paint.edges && paint.edges !== 'fill' ? paint.edges : DEFAULT_LINE_COLOR;
  return {
    source: tileSource(layer, header, 'vector'),
    notes,
    opacityProperty: 'line-opacity',
    layers: [{
      ...common(layer),
      type: 'line',
      'source-layer': names[0],
      paint: {
        'line-color': color,
        'line-width': lineWidthExpression(paint.edge_width_um, 1),
        'line-opacity': opacity(layer),
      },
    }],
  };
}

// ROIs, Tissue sections or domains: GeoJSON already in lon/lat inside the message. Colour "roi" = each shape's
// own colour (its `color` property), white for a shape without one.
function outlineKind(layer) {
  const data = layer.geojson;
  if (!data || typeof data !== 'object') return fail(name(layer) + ': the map message holds no shapes for it');
  const paint = layer.paint || {};
  const own = ['coalesce', ['get', 'color'], DEFAULT_LINE_COLOR];
  const color = !paint.color ? DEFAULT_LINE_COLOR : paint.color === 'roi' ? own : paint.color;
  return {
    source: { type: 'geojson', data },
    notes: [],
    opacityProperty: 'line-opacity',
    layers: [{
      ...common(layer),
      type: 'line',
      paint: {
        'line-color': color,
        'line-width': paint.width > 0 ? Number(paint.width) : 2,
        'line-opacity': opacity(layer),
      },
    }],
  };
}

// One function per kind: (message layer, header summary or undefined) -> { source, layers, opacityProperty,
// notes } or { error }.
export const KINDS = { raster: rasterKind, cells: cellsKind, outline: outlineKind };

// True for the kinds that read a PMTiles file (and so need a header before the style is built).
export function readsTiles(layer) {
  return !!layer && (layer.kind === 'raster' || layer.kind === 'cells');
}

export function buildStyle(message, headers = {}) {
  const msg = message || {};
  const background = msg.background || DEFAULT_BACKGROUND;
  const style = {
    version: 8,
    sources: {},
    layers: [{ id: 'background', type: 'background', paint: { 'background-color': background } }],
  };
  const layers = [];
  const errors = [];
  const notes = [...(msg.notes || [])];
  const seen = new Set(['background']);
  for (const layer of msg.layers || []) {
    const id = layer && layer.id;
    if (!id || seen.has(id)) {
      errors.push({ id: id || null, message: 'a layer of the map message has ' + (id ? "the id '" + id + "' twice" : 'no id') });
      continue;
    }
    seen.add(id);
    let made;
    if (RESERVED_KINDS.includes(layer.kind)) {
      made = fail(name(layer) + ": layers of kind '" + layer.kind + "' are not built yet; the static image shows them");
    } else if (!Object.hasOwn(KINDS, layer.kind)) {
      made = fail(name(layer) + ": unknown kind '" + layer.kind + "'");
    } else {
      made = KINDS[layer.kind](layer, headers[id]);
    }
    if (made.error) {
      errors.push({ id, message: made.error });
      continue;
    }
    style.sources[id] = made.source;
    style.layers.push(...made.layers);
    for (const note of made.notes) if (!notes.includes(note)) notes.push(note);   // the same line is shown once
    layers.push({
      id,
      kind: layer.kind,
      label: layer.label || id,
      visible: layer.visible !== false,
      opacity: opacity(layer),
      styleLayers: made.layers.map((l) => l.id),
      opacityProperty: made.opacityProperty,
    });
  }
  return { style, layers, errors, notes };
}
