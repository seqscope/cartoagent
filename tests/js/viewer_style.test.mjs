// The MapLibre style of the interactive map (cartoagent/viewer/js/src/style.mjs), built from the example map
// message and made-up PMTiles headers. No browser and no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as st from '../../cartoagent/viewer/js/src/style.mjs';
import { lineWidthExpression } from '../../cartoagent/viewer/js/src/um.mjs';

const TEXT = readFileSync(new URL('../data/viewer/message.example.json', import.meta.url), 'utf8');
const message = () => JSON.parse(TEXT);

// Headers and metadata as the pmtiles library returns them (tileType 1 = vector, 2 = png).
const RASTER_HEADER = { tileType: 2, minZoom: 8, maxZoom: 17, minLon: -0.001, minLat: -0.001, maxLon: 0.1, maxLat: 0.11 };
const VECTOR_HEADER = { tileType: 1, minZoom: 10, maxZoom: 18, minLon: 0, minLat: 0, maxLon: 0.09, maxLat: 0.1 };
const VECTOR_META = { vector_layers: [{ id: 'xeniumrangerboundaries', fields: { topK: 'String' } }] };
const headers = () => ({
  l0: st.headerSummary(RASTER_HEADER, {}, 512),
  l1: st.headerSummary(VECTOR_HEADER, VECTOR_META, null),
});

test('headerSummary keeps the tile type, zoom range, bounds, vector layer names and tile size', () => {
  assert.deepEqual(st.headerSummary(VECTOR_HEADER, VECTOR_META, null), {
    tileType: 'mvt', minZoom: 10, maxZoom: 18, bounds: [0, 0, 0.09, 0.1], vectorLayers: ['xeniumrangerboundaries'], tilePx: null,
  });
  assert.deepEqual(st.headerSummary(RASTER_HEADER, null, 256), {
    tileType: 'png', minZoom: 8, maxZoom: 17, bounds: [-0.001, -0.001, 0.1, 0.11], vectorLayers: [], tilePx: 256,
  });
  // bounds that say nothing (all zero) are dropped
  assert.equal(st.headerSummary({ tileType: 3, minZoom: 0, maxZoom: 5, minLon: 0, minLat: 0, maxLon: 0, maxLat: 0 }, {}, 0).bounds, null);
  assert.deepEqual([1, 2, 3, 4, 5, 0, 9, 'JPG', 'pbf', ''].map(st.tileTypeName),
    ['mvt', 'png', 'jpeg', 'webp', 'avif', 'unknown', 'unknown', 'jpeg', 'mvt', 'unknown']);
});

test('the style of the example message: a background, then the layers bottom to top', () => {
  const out = st.buildStyle(message(), headers());
  assert.deepEqual(out.errors, []);
  assert.equal(out.style.version, 8);
  assert.deepEqual(out.style.layers.map((l) => [l.id, l.type]),
    [['background', 'background'], ['l0', 'raster'], ['l1', 'line'], ['l2', 'line']]);
  assert.deepEqual(out.style.layers[0].paint, { 'background-color': '#000000' });
  assert.deepEqual(Object.keys(out.style.sources), ['l0', 'l1', 'l2']);
  assert.deepEqual(out.layers, [
    { id: 'l0', kind: 'raster', label: 'dapi', visible: true, opacity: 1, styleLayers: ['l0'], opacityProperty: 'raster-opacity' },
    { id: 'l1', kind: 'cells', label: 'cells', visible: true, opacity: 1, styleLayers: ['l1'], opacityProperty: 'line-opacity' },
    { id: 'l2', kind: 'outline', label: 'glomeruli', visible: true, opacity: 1, styleLayers: ['l2'], opacityProperty: 'line-opacity' },
  ]);
  // the lines of the message are passed on
  assert.deepEqual(out.notes, ['no H&E in this Catalog (rasters: dapi, sge)']);
  // plain JSON, so it can be handed to MapLibre and reported back to Python
  assert.deepEqual(JSON.parse(JSON.stringify(out)), out);
});

test('a raster layer: https address, zoom range and bounds from the header, tile size as read', () => {
  const out = st.buildStyle(message(), headers());
  assert.deepEqual(out.style.sources.l0, {
    type: 'raster',
    url: 'pmtiles://https://cartostore.s3.amazonaws.com/example-collection/example-dataset/dapi.pmtiles',
    minzoom: 8, maxzoom: 17, bounds: [-0.001, -0.001, 0.1, 0.11], tileSize: 512,
  });
  assert.deepEqual(out.style.layers[1], {
    id: 'l0', source: 'l0', layout: { visibility: 'visible' }, type: 'raster',
    paint: { 'raster-opacity': 1, 'raster-fade-duration': 0, 'raster-resampling': 'linear' },
  });
  // a 256-pixel raster keeps 256
  const h = headers();
  h.l0 = st.headerSummary(RASTER_HEADER, {}, 256);
  assert.equal(st.buildStyle(message(), h).style.sources.l0.tileSize, 256);
});

test('a raster whose tile size could not be read is drawn with 512 and one line says so', () => {
  const h = headers();
  h.l0 = st.headerSummary(RASTER_HEADER, {}, 0);
  const out = st.buildStyle(message(), h);
  assert.deepEqual(out.errors, []);
  assert.equal(out.style.sources.l0.tileSize, 512);
  assert.equal(out.notes.length, 2);
  assert.match(out.notes[1], /layer 'dapi': the tile size could not be read, 512 pixels is assumed/);
});

test('cells are one line layer in one colour: no fill layer, no colour by label', () => {
  const out = st.buildStyle(message(), headers());
  // a local file is addressed by its short key, never by a path
  assert.deepEqual(out.style.sources.l1, { type: 'vector', url: 'pmtiles://k1', minzoom: 10, maxzoom: 18, bounds: [0, 0, 0.09, 0.1] });
  const mine = out.style.layers.filter((l) => l.source === 'l1');
  assert.equal(mine.length, 1);
  assert.equal(mine[0].type, 'line');
  assert.equal(mine[0]['source-layer'], 'xeniumrangerboundaries');       // from the metadata, never guessed
  assert.deepEqual(mine[0].paint, { 'line-color': '#ffffff', 'line-width': lineWidthExpression(0.5, 1), 'line-opacity': 1 });
  assert.ok(Array.isArray(mine[0].paint['line-width']), 'the width in µm follows the zoom');
  assert.ok(!out.style.layers.some((l) => l.type === 'fill'), 'no fill layer in step A');
  assert.ok(!JSON.stringify(out.style).includes('"match"'), 'no match expression in step A');
  assert.ok(!JSON.stringify(out.style).includes('topK'), 'no colour by label in step A');
});

test('the colour of cell outlines: the edges colour when it is a colour, else white; one pixel without a width', () => {
  const line = (paint) => {
    const msg = message();
    msg.layers[1].paint = paint;
    return st.buildStyle(msg, headers()).style.layers[2].paint;
  };
  assert.equal(line({ edges: '#ff0000', edge_width_um: 0.5 })['line-color'], '#ff0000');
  assert.equal(line({ edges: 'black', edge_width_um: 0.5 })['line-color'], 'black');
  assert.equal(line({ edges: 'fill', edge_width_um: 0.5 })['line-color'], '#ffffff');
  assert.equal(line({ edges: null, edge_width_um: null })['line-color'], '#ffffff');
  assert.equal(line({ edges: null, edge_width_um: null })['line-width'], 1);
  assert.equal(line(null)['line-width'], 1);
  // step B fields in the message change nothing in step A
  const msg = message();
  msg.layers[1].paint = { edges: 'fill', edge_width_um: 0.5, fill: true, unlabeled: '#888888' };
  msg.layers[1].colors = [{ k: 0, name: 'a', hex: '#111111' }];
  const out = st.buildStyle(msg, headers());
  assert.ok(!out.style.layers.some((l) => l.type === 'fill'));
  assert.ok(!JSON.stringify(out.style).includes('#111111'));
  // ... but one line under the map says where the cell colours are, once
  const said = (paint, notes) => {
    const m = message();
    m.layers[1].paint = paint;
    if (notes) m.notes = notes;
    return st.buildStyle(m, headers()).notes.filter((n) => n === st.CELL_COLOURS_NOTE).length;
  };
  assert.equal(st.CELL_COLOURS_NOTE, 'cell colours are shown in the static image only');
  assert.equal(said({ edges: 'fill', edge_width_um: 0.5 }), 1);
  assert.equal(said({ edges: '#ff0000', edge_width_um: 0.5, fill: true }), 1);
  assert.equal(said({ edges: 'fill', edge_width_um: 0.5, fill: true }, [st.CELL_COLOURS_NOTE]), 1, 'not said twice');
  assert.equal(said({ edges: '#ff0000', edge_width_um: 0.5 }), 0);
  assert.equal(said({ edges: null, edge_width_um: null }), 0);
});

test('an outline layer: GeoJSON source, each shape in its own colour or all in one', () => {
  const out = st.buildStyle(message(), headers());
  assert.equal(out.style.sources.l2.type, 'geojson');
  assert.deepEqual(out.style.sources.l2.data, message().layers[2].geojson);
  assert.deepEqual(out.style.layers[3], {
    id: 'l2', source: 'l2', layout: { visibility: 'visible' }, type: 'line',
    paint: { 'line-color': ['coalesce', ['get', 'color'], '#ffffff'], 'line-width': 2, 'line-opacity': 1 },
  });
  const msg = message();
  msg.layers[2].paint = { color: '#00ff00', width: 3.5 };
  assert.deepEqual(st.buildStyle(msg, headers()).style.layers[3].paint, { 'line-color': '#00ff00', 'line-width': 3.5, 'line-opacity': 1 });
  msg.layers[2].paint = null;
  assert.deepEqual(st.buildStyle(msg, headers()).style.layers[3].paint, { 'line-color': '#ffffff', 'line-width': 2, 'line-opacity': 1 });
  // no header is needed for it
  assert.equal(st.readsTiles(msg.layers[2]), false);
  assert.equal(st.readsTiles(msg.layers[0]), true);
  assert.equal(st.readsTiles(msg.layers[1]), true);
});

test('visibility, opacity and the lowest zoom of a layer come from the message', () => {
  const msg = message();
  msg.layers[0].visible = false;
  msg.layers[0].opacity = 0.4;
  msg.layers[1].opacity = 0.25;
  msg.layers[1].min_show_zoom = 14;
  msg.layers[2].visible = false;
  msg.layers[2].opacity = 7;                 // out of range: held at 1
  const out = st.buildStyle(msg, headers());
  const [, raster, cells, outline] = out.style.layers;
  assert.equal(raster.layout.visibility, 'none');
  assert.equal(raster.paint['raster-opacity'], 0.4);
  assert.equal(cells.layout.visibility, 'visible');
  assert.equal(cells.paint['line-opacity'], 0.25);
  assert.equal(cells.minzoom, 14);
  assert.equal('minzoom' in raster, false);
  assert.equal(outline.layout.visibility, 'none');
  assert.equal(outline.paint['line-opacity'], 1);
  assert.deepEqual(out.layers.map((l) => [l.visible, l.opacity]), [[false, 0.4], [true, 0.25], [false, 1]]);
  // a hidden layer is still in the style, in its place, so a switch can show it
  assert.deepEqual(out.style.layers.map((l) => l.id), ['background', 'l0', 'l1', 'l2']);
});

test('layer order follows the message, whatever the kinds', () => {
  const msg = message();
  msg.layers.reverse();
  const out = st.buildStyle(msg, headers());
  assert.deepEqual(out.style.layers.map((l) => l.id), ['background', 'l2', 'l1', 'l0']);
  assert.deepEqual(out.layers.map((l) => l.id), ['l2', 'l1', 'l0']);
});

test('the background colour comes from the message (white for H&E), black without one', () => {
  const msg = message();
  msg.background = '#ffffff';
  assert.equal(st.buildStyle(msg, headers()).style.layers[0].paint['background-color'], '#ffffff');
  delete msg.background;
  assert.equal(st.buildStyle(msg, headers()).style.layers[0].paint['background-color'], '#000000');
});

test('a header that does not match the role gives an error line for that layer only', () => {
  // a raster was asked for, vector tiles found
  let h = headers();
  h.l0 = st.headerSummary(VECTOR_HEADER, VECTOR_META, null);
  let out = st.buildStyle(message(), h);
  assert.deepEqual(out.errors, [{ id: 'l0', message: "layer 'dapi': an image layer was asked for, but its file holds vector tiles" }]);
  assert.deepEqual(out.style.layers.map((l) => l.id), ['background', 'l1', 'l2']);
  assert.deepEqual(Object.keys(out.style.sources), ['l1', 'l2']);
  assert.deepEqual(out.layers.map((l) => l.id), ['l1', 'l2']);
  // cell outlines were asked for, image tiles found
  h = headers();
  h.l1 = st.headerSummary(RASTER_HEADER, {}, 512);
  out = st.buildStyle(message(), h);
  assert.deepEqual(out.errors, [{ id: 'l1', message: "layer 'cells': cell outlines were asked for, but its file holds image tiles (png)" }]);
  assert.deepEqual(out.style.layers.map((l) => l.id), ['background', 'l0', 'l2']);
});

test('other reasons a layer is left out, each with one line', () => {
  const lines = (change, hdrs = headers()) => {
    const msg = message();
    change(msg, hdrs);
    const out = st.buildStyle(msg, hdrs);
    assert.equal(out.style.layers.length + out.errors.length, msg.layers.length + 1, 'every layer is drawn or explained');
    return out.errors.map((e) => e.message);
  };
  assert.deepEqual(lines((m, h) => { delete h.l0; }), ["layer 'dapi': the header of its file could not be read"]);
  assert.deepEqual(lines((m) => { m.layers[1].source = null; }), ["layer 'cells': the map message names no file for it"]);
  assert.deepEqual(lines((m, h) => { h.l1 = st.headerSummary(VECTOR_HEADER, {}, null); }),
    ["layer 'cells': its file does not say what its vector layer is called"]);
  assert.deepEqual(lines((m) => { m.layers[2].geojson = null; }), ["layer 'glomeruli': the map message holds no shapes for it"]);
  assert.deepEqual(lines((m) => { m.layers[0].kind = 'tiles3d'; }), ["layer 'dapi': unknown kind 'tiles3d'"]);
  assert.deepEqual(lines((m) => { m.layers[0].kind = 'constructor'; }), ["layer 'dapi': unknown kind 'constructor'"]);
  assert.deepEqual(lines((m) => { m.layers[1].id = 'l0'; }), ["a layer of the map message has the id 'l0' twice"]);
  assert.deepEqual(lines((m) => { delete m.layers[2].id; }), ['a layer of the map message has no id']);
  for (const kind of st.RESERVED_KINDS) {
    assert.deepEqual(lines((m) => { m.layers[1].kind = kind; }),
      ["layer 'cells': layers of kind '" + kind + "' are not built yet; the static image shows them"]);
  }
  assert.deepEqual(st.RESERVED_KINDS, ['factors', 'hex', 'genes', 'molecules']);
});

test('a file with several vector layers shows the first and says so', () => {
  const h = headers();
  h.l1 = st.headerSummary(VECTOR_HEADER, { vector_layers: [{ id: 'cells' }, { id: 'nuclei' }] }, null);
  const out = st.buildStyle(message(), h);
  assert.deepEqual(out.errors, []);
  assert.equal(out.style.layers[2]['source-layer'], 'cells');
  assert.match(out.notes[1], /layer 'cells': its file has 2 vector layers; 'cells' is shown/);
});

test('an empty message gives a style with the background only', () => {
  for (const msg of [{}, null, { layers: [] }]) {
    const out = st.buildStyle(msg);
    assert.deepEqual(out.style, { version: 8, sources: {}, layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#000000' } }] });
    assert.deepEqual([out.layers, out.errors, out.notes], [[], [], []]);
  }
});

test('the message is not changed, and no local path can reach the style', () => {
  const msg = message();
  st.buildStyle(msg, headers());
  assert.deepEqual(msg, message());
  assert.equal(st.sourceAddress({ key: 'k3' }), 'pmtiles://k3');
  assert.equal(st.sourceAddress({ url: 'https://example.org/a.pmtiles' }), 'pmtiles://https://example.org/a.pmtiles');
  assert.equal(st.sourceAddress(null), null);
  assert.equal(st.sourceAddress({}), null);
});

test('the kinds are a table with one function each', () => {
  assert.deepEqual(Object.keys(st.KINDS), ['raster', 'cells', 'outline']);
  for (const f of Object.values(st.KINDS)) assert.equal(typeof f, 'function');
});
