import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import {
  loadModules, fakeDocument, fakeElement, plain, rejectsWith, fakeFetch,
} from './harness.mjs';

const CAT = 'example-dataset-20260101';
const INPUT = 'input[type="file"][accept*=".geojson"]';

function roi(title, catalogId = CAT) {
  return {
    catalogId,
    expectedLoadingOption: 'all',
    zoomLevel: 18,
    title,
    color: '#FF4444',
    geometry: {
      type: 'Feature',
      properties: {},
      geometry: { type: 'MultiPolygon', coordinates: [[[[0, 0], [10, 0], [10, 10], [0, 0]]]] },
    },
  };
}

// A session whose shape array grows when the file input fires (as CartoScope's
// handler would), so the upload verification can see the new ROI.
function session({ shapes = [], withInput = true } = {}) {
  const live = shapes.slice();
  const input = fakeElement('input');
  input.dispatchEvent = function (ev) {
    this.events.push(ev);
    const file = this.files[0];
    const parsed = JSON.parse(file.parts[0].__text);
    live.push({ title: parsed.title, geometry: parsed.geometry });
    return true;
  };
  const doc = fakeDocument({ selectors: withInput ? { [INPUT]: input } : {} });
  const win = loadModules(['roi_io'], {
    document: doc,
    _cartoCatalog: { catalogId: CAT, zoomLevel: 18 },
    _cartoFiber: {
      findShapeArray() {
        if (!live.length) throw new Error('_cartoFiber.findShapeArray: no shape array found');
        return live;
      },
    },
  });
  // Blob keeps its text for the fake input above.
  win.Blob = class extends Blob {
    constructor(parts, opts) { super(parts, opts); this.__text = parts.join(''); }
  };
  return { win, input, live, doc };
}

const FAST = { intervalMs: 0, verifyTimeoutMs: 200, verifyPollMs: 5 };

test('uploadRois rejects a catalogId mismatch with the session', async () => {
  const { win } = session();
  await rejectsWith(win._cartoRoiIo.uploadRois([roi('ROI001')], { catalogId: 'other-dataset' }),
    /catalogId mismatch/);
});

test('uploadRois rejects a payload whose own catalogId differs', async () => {
  const { win } = session();
  await rejectsWith(win._cartoRoiIo.uploadRois([roi('ROI001', 'other')], { catalogId: CAT }),
    /Mismatch dataset id/);
});

test('uploadRois rejects an array payload (one object per file)', async () => {
  const { win } = session();
  await rejectsWith(win._cartoRoiIo.uploadRois([[roi('ROI001')]], { catalogId: CAT }),
    /not a single ROI object/);
});

test('uploadRois refuses a session that already holds duplicate titles', async () => {
  const { win, input } = session({ shapes: [{ title: 'ROI009', geometry: {} }, { title: 'ROI009', geometry: {} }] });
  await rejectsWith(win._cartoRoiIo.uploadRois([roi('ROI010')], { catalogId: CAT }),
    /duplicate ROI titles \(ROI009\)/);
  assert.equal(input.events.length, 0, 'nothing dispatched');
});

test('uploadRois needs the ROI panel file input', async () => {
  const { win } = session({ withInput: false });
  await rejectsWith(win._cartoRoiIo.uploadRois([roi('ROI001')], { catalogId: CAT }),
    /open the ROI panel first/);
});

test('uploadRois dispatches one ROI per file and verifies it in the live array', async () => {
  const { win, input } = session();
  const res = plain(await win._cartoRoiIo.uploadRois([roi('ROI001')], { catalogId: CAT, ...FAST }));
  assert.equal(input.events.length, 1);
  assert.equal(input.files.length, 1);
  assert.equal(input.files[0].name, 'ROI001.geojson');
  assert.equal(res.attempted, 1);
  assert.equal(res.dispatched, 1);
  // The zero-ROI session has no shape array before the upload: not verified.
  assert.equal(res.uploaded, null);
  assert.match(res.verifyError, /not checked/);
});

test('uploadRois counts a verified upload on a session with ROIs', async () => {
  const { win } = session({ shapes: [{ title: 'ROI000', geometry: {} }] });
  const res = plain(await win._cartoRoiIo.uploadRois([roi('ROI001')], { catalogId: CAT, ...FAST }));
  assert.equal(res.uploaded, 1);
  assert.deepEqual(res.missing, []);
});

function stagedServer() {
  const base = 'http://127.0.0.1:8766/';
  const a = JSON.stringify(roi('ROI001'));
  const b = JSON.stringify(roi('ROI002'));
  const sha = (s) => createHash('sha256').update(s).digest('hex');
  const manifest = {
    files: [
      { path: 'per_roi/00_ROI001.geojson', title: 'ROI001', sha256: sha(a), bytes: Buffer.byteLength(a) },
      { path: 'per_roi/01_ROI002.geojson', title: 'ROI002', sha256: sha(b), bytes: Buffer.byteLength(b) },
    ],
  };
  return {
    base,
    table: {
      [base + 'manifest.json']: manifest,
      [base + 'per_roi/00_ROI001.geojson']: a,
      [base + 'per_roi/01_ROI002.geojson']: b,
    },
  };
}

test('uploadRois opts.fetchFrom reads one ROI from a loopback manifest', async () => {
  const { win, input } = session({ shapes: [{ title: 'ROI000', geometry: {} }] });
  const srv = stagedServer();
  const log = [];
  win.fetch = fakeFetch(srv.table, log);
  const res = plain(await win._cartoRoiIo.uploadRois(null, {
    catalogId: CAT, fetchFrom: srv.base + 'manifest.json', title: 'ROI002', ...FAST,
  }));
  assert.deepEqual(log, [srv.base + 'manifest.json', srv.base + 'per_roi/01_ROI002.geojson']);
  assert.equal(input.events.length, 1);
  assert.equal(res.uploaded, 1);
  assert.deepEqual(res.fetched.titles, ['ROI002']);
  assert.equal(res.fetched.sha256Checked, 1);
});

test('uploadRois opts.fetchFrom refuses a non-loopback URL', async () => {
  const { win } = session();
  win.fetch = () => { throw new Error('must not fetch'); };
  await rejectsWith(win._cartoRoiIo.uploadRois(null, {
    catalogId: CAT, fetchFrom: 'https://example.org/manifest.json',
  }), /loopback/);
});

test('uploadRois opts.fetchFrom rejects a sha256 mismatch and an unknown title', async () => {
  const { win } = session();
  const srv = stagedServer();
  srv.table[srv.base + 'manifest.json'].files[0].sha256 = '0'.repeat(64);
  win.fetch = fakeFetch(srv.table);
  await rejectsWith(win._cartoRoiIo.uploadRois(null, {
    catalogId: CAT, fetchFrom: srv.base + 'manifest.json', title: 'ROI001', ...FAST,
  }), /sha256/);
  await rejectsWith(win._cartoRoiIo.uploadRois(null, {
    catalogId: CAT, fetchFrom: srv.base + 'manifest.json', title: 'ROI404', ...FAST,
  }), /not in the manifest: ROI404/);
});

test('uploadRois opts.fetchFrom keeps the catalogId double-entry check', async () => {
  const { win } = session();
  win.fetch = () => { throw new Error('must not fetch'); };
  await rejectsWith(win._cartoRoiIo.uploadRois(null, {
    catalogId: 'other', fetchFrom: 'http://127.0.0.1:8766/manifest.json',
  }), /catalogId mismatch/);
});

function downloadSession(shapes) {
  return loadModules(['roi_io'], {
    document: fakeDocument(),
    _cartoCatalog: { catalogId: CAT, zoomLevel: 18 },
    _cartoFiber: { findShapeArray: () => shapes },
  });
}

const SHAPES = [
  {
    id: 'roi-bookmark-ROI001', title: 'ROI001', color: '#00FF00', status: 'Fully Loaded', catalogId: CAT,
    geometry: { type: 'Feature', properties: {}, geometry: { type: 'MultiPolygon', coordinates: [[[[1, 2], [3, 4], [5, 6], [1, 2]]]] } },
  },
  {
    id: 'roi-1234', title: 'ROI002', color: '#0000FF',
    geometry: { type: 'Polygon', coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] },
  },
  { title: 'no geometry' },
];

test('downloadRoisGeojson maps records and strips roi-bookmark-', async () => {
  const win = downloadSession(SHAPES);
  const fc = plain(await win._cartoRoiIo.downloadRoisGeojson({ catalogId: CAT }));
  assert.equal(fc.type, 'FeatureCollection');
  assert.equal(fc.features.length, 2);
  assert.deepEqual(fc.features[0].properties, { id: 'ROI001', title: 'ROI001', color: '#00FF00', status: 'Fully Loaded' });
  assert.deepEqual(fc.features[0].geometry, { type: 'MultiPolygon', coordinates: [[[[1, 2], [3, 4], [5, 6], [1, 2]]]] });
  assert.deepEqual(fc.features[1].properties, { id: 'roi-1234', title: 'ROI002', color: '#0000FF', status: null });
  assert.equal(fc.features[1].geometry.type, 'Polygon');
});

test('downloadRoisGeojson rejects an ROI from another Dataset', async () => {
  const win = downloadSession([{ ...SHAPES[0], catalogId: 'other' }]);
  await rejectsWith(win._cartoRoiIo.downloadRoisGeojson({ catalogId: CAT }), /different dataset/);
});

test('downloadRoisGeojson opts.saveAs saves a local file through <a download>', async () => {
  const win = downloadSession(SHAPES);
  const res = plain(await win._cartoRoiIo.downloadRoisGeojson({ catalogId: CAT, saveAs: '../x/session rois' }));
  assert.equal(res.saved, 'session rois.geojson');
  assert.equal(res.features, 2);
  assert.ok(res.bytes > 0);
  const a = win.document.created[0];
  assert.equal(a.tagName, 'A');
  assert.equal(a.download, 'session rois.geojson');
  assert.equal(a.clicks, 1);
  assert.match(a.href, /^blob:/);
  assert.equal(win.document.body.children.length, 0, 'link removed again');
  const blob = win.objectUrls[0];
  const saved = JSON.parse(await blob.text());
  assert.equal(saved.features.length, 2);
  assert.equal(saved._pad, undefined);
});

test('downloadRoisGeojson saveAs:true names the file after the Dataset id', async () => {
  const win = downloadSession(SHAPES);
  const res = plain(await win._cartoRoiIo.downloadRoisGeojson({ catalogId: CAT, saveAs: true }));
  assert.equal(res.saved, CAT + '.rois.geojson');
});

test('duplicateTitles counts repeated titles and treats a zero-ROI session as none', () => {
  const win = downloadSession([{ title: 'A' }, { title: 'B' }, { title: 'A' }, { title: 'A' }, { title: 'B' }, { title: 'C' }]);
  assert.deepEqual(plain(win._cartoRoiIo.duplicateTitles()), { A: 3, B: 2 });
  const empty = loadModules(['roi_io'], {
    _cartoFiber: { findShapeArray() { throw new Error('_cartoFiber.findShapeArray: no shape array found'); } },
  });
  assert.deepEqual(plain(empty._cartoRoiIo.duplicateTitles()), {});
});
