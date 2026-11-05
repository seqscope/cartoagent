import test from 'node:test';
import assert from 'node:assert/strict';
import { loadModules, plain, throwsWith } from './harness.mjs';

const R = 6378137;
// The framing formula of the per-cell review script: spatial µm (= EPSG:3857
// metres) → map centre in lng/lat.
const percellLngLat = (cx, cy) => [cx / R * 180 / Math.PI, Math.atan(Math.sinh(cy / R)) * 180 / Math.PI];

function burst(globals = {}) {
  return loadModules(['burst'], globals);
}

test('the exact transform round-trips the percell framing formula within 1e-9 µm over 50 mm', () => {
  const toSpatial = burst()._cartoBurst.makeLnglatToSpatial();
  assert.equal(toSpatial.model, 'web-mercator');
  let worst = 0;
  const steps = 200;
  for (let i = 0; i <= steps; i++) {
    for (let j = 0; j <= steps; j++) {
      const x = -50000 + (100000 * i) / steps + 0.123456;
      const y = -50000 + (100000 * j) / steps + 0.654321;
      const [lng, lat] = percellLngLat(x, y);
      const [sx, sy] = toSpatial(lng, lat);
      worst = Math.max(worst, Math.abs(sx - x), Math.abs(sy - y));
      const back = toSpatial.inverse(x, y);
      assert.equal(back[0], lng);
      assert.ok(Math.abs(back[1] - lat) < 1e-15);
    }
  }
  assert.ok(worst < 1e-9, 'worst round-trip error ' + worst + ' µm');
});

test('the exact transform equals R·lng·π/180 and R·ln tan(π/4 + lat·π/360)', () => {
  const toSpatial = burst()._cartoBurst.makeLnglatToSpatial();
  for (const [lng, lat] of [[0.1, 0.2], [-0.3, 0.4], [0.01, -0.45], [12, 45]]) {
    const [sx, sy] = toSpatial(lng, lat);
    assert.ok(Math.abs(sx - R * lng * Math.PI / 180) < 1e-6);
    const ref = R * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360));
    assert.ok(Math.abs(sy - ref) < 1e-6 * Math.max(1, Math.abs(ref)));
  }
});

test('cal is only an override: the linear model and its inverse', () => {
  const { makeLnglatToSpatial } = burst()._cartoBurst;
  const f = makeLnglatToSpatial({ scale: 2, offX: 1, offY: -1 });
  assert.equal(f.model, 'linear-cal');
  assert.deepEqual(plain(f(3, 5)), [2, 2]);
  assert.deepEqual(plain(f.inverse(2, 2)), [3, 5]);
  throwsWith(() => makeLnglatToSpatial({ scale: 0, offX: 0, offY: 0 }), /scale != 0/);
});

test('transformDrawGeom turns a Draw Polygon into a µm MultiPolygon', () => {
  const { transformDrawGeom, makeLnglatToSpatial } = burst()._cartoBurst;
  const ring = [[0, 0], [0.001, 0], [0.001, 0.001], [0, 0]];
  const out = plain(transformDrawGeom({ type: 'Polygon', coordinates: [ring] }));
  assert.equal(out.type, 'MultiPolygon');
  assert.equal(out.coordinates.length, 1);
  assert.equal(out.coordinates[0][0].length, 4);
  const f = makeLnglatToSpatial();
  assert.deepEqual(out.coordinates[0][0][2], plain(f(0.001, 0.001)));
  assert.ok(Math.abs(out.coordinates[0][0][1][0] - 111.31949079327357) < 1e-9);
  const multi = plain(transformDrawGeom({ type: 'MultiPolygon', coordinates: [[ring], [ring]] }, f));
  assert.equal(multi.coordinates.length, 1, 'only the first polygon is kept');
  throwsWith(() => transformDrawGeom({ type: 'Point', coordinates: [0, 0] }), /Polygon or MultiPolygon/);
});

test('fitDriftAffine recovers known coefficients', () => {
  const { fitDriftAffine } = burst()._cartoBurst;
  const dx = { a: 3.7757, b_sx: -0.001872, c_sy: 0.0000002 };
  const dy = { a: -26.966, b_sx: 0.0004, c_sy: -0.001874 };
  const pts = [[1600, 13400], [1900, 13450], [1750, 13800], [1620, 13790], [1880, 13600], [1700, 13550]];
  const refs = pts.map(([sx, sy]) => ({
    sx, sy,
    dx_um: dx.a + dx.b_sx * sx + dx.c_sy * sy,
    dy_um: dy.a + dy.b_sx * sx + dy.c_sy * sy,
  }));
  const fit = plain(fitDriftAffine(refs));
  assert.equal(fit.nRefs, 6);
  for (const [got, want] of [[fit.fitDx, dx], [fit.fitDy, dy]]) {
    assert.ok(Math.abs(got.a - want.a) < 1e-8, `a ${got.a} vs ${want.a}`);
    assert.ok(Math.abs(got.b_sx - want.b_sx) < 1e-12);
    assert.ok(Math.abs(got.c_sy - want.c_sy) < 1e-12);
  }
});

test('fitDriftAffine throws on collinear or too few points', () => {
  const { fitDriftAffine } = burst()._cartoBurst;
  const line = [0.1, 1.7, 3.3, 7.9, 12.25].map((t) => ({
    sx: 1600.3 + t * 0.7, sy: 13400.1 + t * 1.3, dx_um: 0.5 + t * 1e-3, dy_um: 1.2,
  }));
  throwsWith(() => fitDriftAffine(line), /collinear/);
  const same = [1, 2, 3].map(() => ({ sx: 5, sy: 5, dx_um: 0, dy_um: 0 }));
  throwsWith(() => fitDriftAffine(same), /collinear/);
  throwsWith(() => fitDriftAffine(line.slice(0, 2)), />= 3 reference points/);
  throwsWith(() => fitDriftAffine([{ sx: 0, sy: 0, dx_um: NaN, dy_um: 0 }, { sx: 1, sy: 0, dx_um: 0, dy_um: 0 }, { sx: 0, sy: 1, dx_um: 0, dy_um: 0 }]), /finite/);
});

function fakeMapDraw() {
  const handlers = {};
  let features = [];
  const map = {
    getZoom: () => 18, getCanvas: () => ({}),
    on(ev, h) { handlers[ev] = h; }, off(ev) { delete handlers[ev]; },
  };
  const draw = {
    getAll: () => ({ features }), add() {}, deleteAll() { features = []; },
    _set(f) { features = f; },
  };
  return { map, draw, handlers };
}

test('install refuses without catalogId or zoomLevel', () => {
  const md = fakeMapDraw();
  const stubs = {
    _cartoFiber: { findMapDraw: () => md },
    _cartoRoiIo: { uploadRois: () => Promise.resolve({ errors: [] }) },
  };
  let win = burst({ ...stubs, _cartoCatalog: { catalogId: 'ds', zoomLevel: 18 } });
  throwsWith(() => win._cartoBurst.install({ nextNum: 1 }), /opts.catalogId is required/);
  throwsWith(() => win._cartoBurst.install({ catalogId: 'other', nextNum: 1 }), /catalogId mismatch/);
  throwsWith(() => win._cartoBurst.install({ catalogId: 'ds' }), /nextNum/);
  win = burst({ ...stubs, _cartoCatalog: { catalogId: 'ds' } });
  throwsWith(() => win._cartoBurst.install({ catalogId: 'ds', nextNum: 1 }), /zoomLevel is required/);
  win = burst(stubs);
  throwsWith(() => win._cartoBurst.install({ catalogId: 'ds', nextNum: 1 }), /_cartoCatalog is not set/);
});

test('install without cal uploads each finished polygon as a numbered µm ROI', async () => {
  const md = fakeMapDraw();
  const uploads = [];
  const win = burst({
    console: { log() {}, error() {} },
    _cartoCatalog: { catalogId: 'ds', zoomLevel: 18 },
    _cartoFiber: { findMapDraw: () => md },
    _cartoRoiIo: {
      uploadRois(rois, opts) { uploads.push(plain({ rois, opts })); return Promise.resolve({ errors: [], missing: [] }); },
    },
  });
  const res = plain(win._cartoBurst.install({ catalogId: 'ds', nextNum: 7, prefix: 'G', color: '#00FF00', max: 2 }));
  assert.deepEqual(res, { installed: true, next: 'G007', color: '#00FF00', max: 2, transform: 'web-mercator' });

  const ring = [[0, 0], [0.001, 0], [0.001, 0.001], [0, 0]];
  md.draw._set([{ geometry: { type: 'Polygon', coordinates: [ring] } }]);
  md.handlers['draw.selectionchange']({ features: [{}] }); // still selected: ignored
  assert.equal(uploads.length, 0);
  md.handlers['draw.selectionchange']({ features: [] });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(uploads.length, 1);
  const roi = uploads[0].rois[0];
  assert.equal(roi.title, 'G007');
  assert.equal(roi.catalogId, 'ds');
  assert.equal(roi.zoomLevel, 18);
  assert.equal(roi.color, '#00FF00');
  assert.equal(roi.geometry.geometry.type, 'MultiPolygon');
  assert.ok(Math.abs(roi.geometry.geometry.coordinates[0][0][1][0] - 111.31949079327357) < 1e-9);
  assert.equal(uploads[0].opts.catalogId, 'ds');
  assert.deepEqual(plain(win._cartoBurst.status()), {
    active: true, count: 1, next: 'G008', max: 2, errors: 0, transform: 'web-mercator',
  });

  md.draw._set([{ geometry: { type: 'Polygon', coordinates: [ring] } }]);
  md.handlers['draw.selectionchange']({ features: [] });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(uploads.length, 2);
  // max reached: the listener uninstalled itself
  assert.equal(md.handlers['draw.selectionchange'], undefined);
  assert.deepEqual(plain(win._cartoBurst.status()), { active: false, count: 0 });
  assert.deepEqual(plain(win._cartoBurst.uninstall()), { stopped: false, count: 0, note: 'no burst listener installed' });
});

test('a failed upload is recorded and not counted toward max', async () => {
  const md = fakeMapDraw();
  const win = burst({
    console: { log() {}, error() {} },
    _cartoCatalog: { catalogId: 'ds', zoomLevel: 18 },
    _cartoFiber: { findMapDraw: () => md },
    _cartoRoiIo: { uploadRois: () => Promise.reject(new Error('no file input')) },
  });
  win._cartoBurst.install({ catalogId: 'ds', nextNum: 1 });
  md.draw._set([{ geometry: { type: 'Polygon', coordinates: [[[0, 0], [1e-4, 0], [0, 1e-4], [0, 0]]] } }]);
  md.handlers['draw.selectionchange']({ features: [] });
  await new Promise((r) => setTimeout(r, 0));
  const st = plain(win._cartoBurst.status());
  assert.equal(st.count, 0);
  assert.equal(st.errors, 1);
  assert.equal(st.next, 'ROI002', 'the number is claimed even when the upload fails');
  const stop = plain(win._cartoBurst.uninstall());
  assert.equal(stop.stopped, true);
  assert.match(stop.errors[0].message, /no file input/);
});

test('measureReferenceDrift is near zero when CartoScope renders with the exact transform', () => {
  const toLngLat = (x, y) => percellLngLat(x, y);
  const refs = [[1000, 2000], [1500, 2600], [900, 3100]];
  const shapes = refs.map(([x, y], i) => ({
    title: '#0000' + i,
    geometry: { geometry: { type: 'MultiPolygon', coordinates: [[[[x, y], [x + 10, y], [x + 10, y + 10 + i], [x, y]]]] } },
  }));
  const sources = {};
  shapes.forEach((s, i) => {
    const ring = s.geometry.geometry.coordinates[0][0].map(([x, y]) => toLngLat(x, y));
    sources['s-roi-' + i] = { data: { geometry: { type: 'Polygon', coordinates: [ring] } } };
  });
  sources['s-roi-bookmark-x'] = { data: { geometry: { type: 'Polygon', coordinates: [[[0, 0]]] } } };
  const win = burst({
    _cartoFiber: {
      findShapeArray: () => shapes,
      findMapDraw: () => ({ map: { getStyle: () => ({ sources }) } }),
    },
  });
  const out = plain(win._cartoBurst.measureReferenceDrift({}));
  assert.equal(out.length, 3);
  for (const r of out) {
    // centroid of lng/lat vertices vs lng/lat of the centroid: µm-scale rings
    // keep this well below a nanometre-per-µm level
    assert.ok(Math.abs(r.dx_um) < 1e-6 && Math.abs(r.dy_um) < 1e-6, JSON.stringify(r));
  }
  assert.deepEqual(out.map((r) => r.matchedSource), ['s-roi-0', 's-roi-1', 's-roi-2']);
});
