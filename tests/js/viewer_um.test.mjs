// The µm arithmetic of the interactive map (cartoagent/viewer/js/src/um.mjs). No browser and no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as um from '../../cartoagent/viewer/js/src/um.mjs';

const MESSAGE = JSON.parse(readFileSync(new URL('../data/viewer/message.example.json', import.meta.url), 'utf8'));
const close = (a, b, tol, what) => assert.ok(Math.abs(a - b) <= tol, (what || '') + ' ' + a + ' is not within ' + tol + ' of ' + b);

// Printed by cartoagent.raster.lonlat_to_um (Python) for these lon/lat pairs.
const PYTHON_POINTS = [
  [[0.016485, 0.071432], [1835.1018057271149, 7951.7759262779055]],
  [[0.1, 0.2], [11131.949079327358, 22263.943371932768]],
  [[-0.3, 0.4], [-33395.847237982074, 44528.15802684738]],
  [[0.01, -0.45], [1113.1949079327358, -50094.28587085411]],
  [[12, 45], [1335833.8895192828, 5621521.486192066]],
];
// Printed by cartoagent.raster.um_per_px(zoom, 512) (Python).
const PYTHON_UM_PER_PX = [[0, 78271.51696402048], [10, 76.43702828517625], [17, 0.5971642834779395], [22, 0.01866138385868561]];

test('R is the number of cartoagent/raster.py', () => {
  assert.equal(um.R, 20037508.342789244);
});

test('lon/lat -> µm equals the Python numbers on fixed points', () => {
  for (const [[lon, lat], [x, y]] of PYTHON_POINTS) {
    const got = um.lonLatToUm(lon, lat);
    close(got[0], x, 1e-6 * Math.max(1, Math.abs(x) * 1e-3), 'x');
    close(got[1], y, 1e-6 * Math.max(1, Math.abs(y) * 1e-3), 'y');
  }
});

test('µm -> lon/lat is the inverse: the Python points come back, and a grid round-trips within 1e-6 µm', () => {
  for (const [[lon, lat], [x, y]] of PYTHON_POINTS) {
    const got = um.umToLonLat(x, y);
    close(got[0], lon, 1e-12, 'lon');
    close(got[1], lat, 1e-12, 'lat');
  }
  let worst = 0;
  for (let i = 0; i <= 40; i++) {
    for (let j = 0; j <= 40; j++) {
      const x = -50000 + 2500 * i + 0.123456;
      const y = -50000 + 2500 * j + 0.654321;
      const [bx, by] = um.lonLatToUm(...um.umToLonLat(x, y));
      worst = Math.max(worst, Math.abs(bx - x), Math.abs(by - y));
    }
  }
  assert.ok(worst < 1e-6, 'worst round-trip error ' + worst + ' µm');
});

test('µm per pixel at a zoom equals the Python numbers, and zoomForUmPerPx is its inverse', () => {
  for (const [zoom, want] of PYTHON_UM_PER_PX) {
    close(um.umPerPx(zoom), want, want * 1e-12, 'zoom ' + zoom);
    close(um.zoomForUmPerPx(want), zoom, 1e-9, 'zoom for ' + want);
  }
  close(um.umPerPx(15.5), um.umPerPx(15) / Math.SQRT2, 1e-12, 'half a zoom level');
  assert.throws(() => um.zoomForUmPerPx(0), /above 0/);
});

test('mirrorY flips a screen y only when the map is mirrored, and is its own inverse', () => {
  assert.equal(um.mirrorY(100, 480, false), 100);
  assert.equal(um.mirrorY(100, 480, true), 380);
  assert.equal(um.mirrorY(um.mirrorY(100, 480, true), 480, true), 100);
});

test('the first view of the example message: centre of the frame, the frame fills the box', () => {
  const corners = MESSAGE.frame_lonlat.map(([lon, lat]) => um.lonLatToUm(lon, lat));
  const [xmin, ymin, xmax, ymax] = um.boxAround(corners);
  const height = 480;
  const width = height * MESSAGE.aspect;
  const cam = um.camera(MESSAGE, width, height);
  assert.equal(cam.bearing, 0);
  close(cam.centerUm[0], (xmin + xmax) / 2, 1e-6, 'centre x');
  close(cam.centerUm[1], (ymin + ymax) / 2, 1e-6, 'centre y');
  const back = um.lonLatToUm(...cam.center);
  close(back[0], cam.centerUm[0], 1e-6, 'centre lon');
  close(back[1], cam.centerUm[1], 1e-6, 'centre lat');
  // the frame is 4:3 like the box (within the rounding of the example's lon/lat), so both sides fit
  close(cam.umPerPx, (xmax - xmin) / width, 0.01, 'µm per pixel from the width');
  close(cam.umPerPx, (ymax - ymin) / height, 0.01, 'µm per pixel from the height');
  close(um.umPerPx(cam.zoom), cam.umPerPx, 1e-9, 'zoom');
});

test('the first view of a turned frame fits the upright box around the turned frame', () => {
  // an 800 x 500 µm frame
  const frame = [[600, 3500], [1400, 3500], [1400, 3000], [600, 3000]];
  const msg = (bearing) => ({ frame_lonlat: frame.map(([x, y]) => um.umToLonLat(x, y)), bearing });
  // no turn: 1 µm per pixel in an 800 x 500 box
  close(um.camera(msg(0), 800, 500).umPerPx, 1, 1e-6);
  // quarter turns either way: the frame is 500 wide and 800 high on screen
  for (const b of [90, -90]) {
    const cam = um.camera(msg(b), 500, 800);
    close(cam.umPerPx, 1, 1e-6, 'bearing ' + b);
    assert.equal(cam.bearing, b);
  }
  close(um.camera(msg(180), 800, 500).umPerPx, 1, 1e-6);
  // 30 degrees: the box around the turned frame is 800 cos30 + 500 sin30 by 800 sin30 + 500 cos30 µm
  const w = 800 * Math.cos(Math.PI / 6) + 500 * 0.5;
  const h = 800 * 0.5 + 500 * Math.cos(Math.PI / 6);
  const [bw, bh] = [Math.ceil(w / 1.25), Math.ceil(h / 1.25)];
  for (const b of [30, -30]) {
    // without the static image's scale the fit is only near it (the box is a whole number of pixels) ...
    close(um.camera(msg(b), bw, bh).umPerPx, 1.25, 0.005, 'fitted, bearing ' + b);
    // ... with it, as an argument or as the message field um_per_px, the scale is used unchanged
    const cam = um.camera(msg(b), bw, bh, 1.25);
    close(cam.umPerPx, 1.25, 1e-9, 'given, bearing ' + b);
    close(um.umPerPx(cam.zoom), 1.25, 1e-9, 'zoom, bearing ' + b);
    close(um.camera({ ...msg(b), um_per_px: 1.25 }, bw, bh).umPerPx, 1.25, 1e-9, 'message field, bearing ' + b);
    close(um.camera({ ...msg(b), um_per_px: 2 }, bw, bh, 1.25).umPerPx, 1.25, 1e-9, 'the argument wins');
  }
  assert.throws(() => um.camera(msg(30), bw, bh, 0), /above 0/);
  // a box with another shape: the frame still fits, on its tighter side
  close(um.camera(msg(0), 800, 1000).umPerPx, 1, 1e-6);
  close(um.camera(msg(0), 400, 500).umPerPx, 2, 1e-6);
});

test('camera refuses a message without four corners, a frame without area and an empty box', () => {
  assert.throws(() => um.camera({ frame_lonlat: [[0, 0]] }, 10, 10), /four frame corners/);
  assert.throws(() => um.camera({ frame_lonlat: [[0, 0], [0, 0], [0, 0], [0, 0]] }, 10, 10), /no area/);
  assert.throws(() => um.camera(MESSAGE, 0, 10), /width and a height/);
});

test('line width in pixels follows the zoom and never goes under the minimum', () => {
  const z = um.zoomForUmPerPx(0.25);
  close(um.lineWidthPx(0.5, z), 2, 1e-9);
  close(um.lineWidthPx(0.5, z + 1), 4, 1e-9);
  assert.equal(um.lineWidthPx(0.5, z - 5), 1);
  assert.equal(um.lineWidthPx(0.5, z - 5, 0.5), 0.5);
});

// What MapLibre computes for ["interpolate", ["exponential", base], ["zoom"], z0, v0, z1, v1, ...].
function interpolate(expr, zoom) {
  if (typeof expr === 'number') return expr;
  const [op, [kind, base], input, ...stops] = expr;
  assert.deepEqual([op, kind, input], ['interpolate', 'exponential', ['zoom']]);
  if (zoom <= stops[0]) return stops[1];
  for (let i = 2; i < stops.length; i += 2) {
    if (zoom <= stops[i]) {
      const [z0, v0, z1, v1] = [stops[i - 2], stops[i - 1], stops[i], stops[i + 1]];
      const t = (base ** (zoom - z0) - 1) / (base ** (z1 - z0) - 1);
      return v0 + t * (v1 - v0);
    }
  }
  return stops[stops.length - 1];
}

test('the line width expression gives the same pixels as lineWidthPx at every zoom', () => {
  for (const [widthUm, minPx] of [[0.5, 1], [2, 1], [0.5, 0.25], [50000, 1]]) {
    const expr = um.lineWidthExpression(widthUm, minPx);
    assert.ok(Array.isArray(expr), 'an expression for ' + widthUm + ' µm');
    // MapLibre needs the stop zooms in strictly rising order (stops are zoom, width pairs from position 3 on)
    for (let i = 5; i < expr.length; i += 2) {
      assert.ok(expr[i] > expr[i - 2], 'stop zooms rise');
      assert.ok(expr[i + 1] >= expr[i - 1], 'stop widths do not fall');
    }
    for (let zoom = 0; zoom <= 24; zoom += 0.37) {
      const want = um.lineWidthPx(widthUm, zoom, minPx);
      close(interpolate(expr, zoom), want, 1e-9 * Math.max(1, want), widthUm + ' µm at zoom ' + zoom.toFixed(2));
    }
  }
});

test('without a width in µm, or when the line never passes the minimum, the width is one number', () => {
  assert.equal(um.lineWidthExpression(null), 1);
  assert.equal(um.lineWidthExpression(undefined, 2), 2);
  assert.equal(um.lineWidthExpression(0), 1);
  assert.equal(um.lineWidthExpression(0.001), 1);      // 0.001 µm is under 1 pixel even at zoom 24
});

test('the scale bar is 1, 2 or 5 x 10^n µm and near 100 pixels', () => {
  const cases = [[1, 100], [0.25, 20], [0.3, 20], [0.4, 50], [1.25, 100], [1.5, 200], [4, 500], [0.004, 0.5],
    [0.0123, 1], [76.43702828517625, 10000]];
  for (const [perPx, want] of cases) {
    const bar = um.scaleBar(perPx);
    assert.equal(bar.um, want, 'at ' + perPx + ' µm per pixel');
    close(bar.px, want / perPx, 1e-9, 'pixels');
    assert.ok(bar.px > 60 && bar.px < 160, 'bar of ' + bar.px + ' pixels at ' + perPx + ' µm per pixel');
    assert.equal(bar.label, want + ' µm');
  }
  for (let zoom = 3; zoom <= 24; zoom += 0.21) {
    const bar = um.scaleBar(um.umPerPx(zoom));
    const lead = bar.um / 10 ** Math.floor(Math.log10(bar.um) + 1e-9);
    assert.ok([1, 2, 5].some((m) => Math.abs(lead - m) < 1e-9), bar.um + ' µm is not 1, 2 or 5 x 10^n');
    assert.ok(bar.px > 60 && bar.px < 160, 'bar of ' + bar.px + ' pixels at zoom ' + zoom);
  }
  assert.equal(um.scaleBar(1, 1, 300).um, 200);         // nearest to 300 pixels (200 and 500 are equally far in ratio)
  assert.throws(() => um.scaleBar(0), /above 0/);
});

test('with an Expansion factor the bar is in tissue µm and says so', () => {
  // 4 Catalog µm per pixel at 4x expansion is 1 tissue µm per pixel
  const bar = um.scaleBar(4, 4);
  assert.equal(bar.um, 100);
  close(bar.px, 100, 1e-9);
  assert.equal(bar.label, '100 µm, expansion-corrected (4x)');
  assert.equal(um.scaleBar(3.5, 3.5).label, '100 µm, expansion-corrected (3.5x)');
  assert.equal(um.expansionNote(1), '');
  assert.equal(um.expansionNote(null), '');
  assert.equal(um.scaleBar(1, null).label, '100 µm');
});

test('the printed view: the upright box around the corners, the centre, µm per pixel', () => {
  const corners = [[600, 3500], [1400, 3500], [1400, 3000], [600, 3000]];
  assert.deepEqual(um.boxAround(corners), [600, 3000, 1400, 3500]);
  assert.equal(um.viewText(corners, [1000, 3250], 1.25),
    '--bbox 600.0 3000.0 1400.0 3500.0   centre 1000.0 3250.0   1.2500 µm per pixel');
  // corners in any order, rounded to 0.1 µm, never "-0.0"
  const turned = [[1617.14, 3250], [1000, 3846.96], [382.86, 3250], [1000, 2653.04]];
  assert.equal(um.viewText(turned, [-0.01, 0.04], 0.59716428),
    '--bbox 382.9 2653.0 1617.1 3847.0   centre 0.0 0.0   0.5972 µm per pixel');
  assert.throws(() => um.boxAround([]), /no points/);
});

test('the printed --bbox of the first view equals the frame of the message', () => {
  const height = 480;
  const width = height * MESSAGE.aspect;
  const cam = um.camera(MESSAGE, width, height);
  // the four corners of the box, as µm, for an unturned view (y up inside MapLibre)
  const half = [(width / 2) * cam.umPerPx, (height / 2) * cam.umPerPx];
  const corners = [[-1, 1], [1, 1], [1, -1], [-1, -1]].map(([sx, sy]) => [cam.centerUm[0] + sx * half[0], cam.centerUm[1] + sy * half[1]]);
  const frame = um.boxAround(MESSAGE.frame_lonlat.map(([lon, lat]) => um.lonLatToUm(lon, lat)));
  um.boxAround(corners).forEach((v, i) => close(v, frame[i], cam.umPerPx, 'side ' + i));   // within one pixel
  assert.match(um.viewText(corners, cam.centerUm, cam.umPerPx), /^--bbox( -?\d+\.\d){4} {3}centre( -?\d+\.\d){2} {3}\d+\.\d{4} µm per pixel$/);
});
