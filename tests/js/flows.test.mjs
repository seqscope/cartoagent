import test from 'node:test';
import assert from 'node:assert/strict';
import { loadModules, plain, rejectsWith } from './harness.mjs';

function flows(globals = {}) {
  return loadModules(['flows'], {
    _cartoFiber: { findShapeArray() { throw new Error('unused'); } },
    _cartoUi: {},
    ...globals,
  });
}

test('_showsTitle: a longer title with the same prefix does not count', () => {
  const { showsTitle } = flows()._cartoFlows._internal;
  assert.equal(showsTitle('ROI1', 'ROI1'), true);
  assert.equal(showsTitle('ROI1 Fully Loaded', 'ROI1'), true);
  assert.equal(showsTitle('ROI1-left', 'ROI1'), true);
  assert.equal(showsTitle('ROI10', 'ROI1'), false);
  assert.equal(showsTitle('ROI10 Fully Loaded', 'ROI1'), false);
  assert.equal(showsTitle('xROI1', 'ROI1'), false);
  assert.equal(showsTitle('ROI1', ''), false);
  assert.equal(showsTitle('ROI1', null), false);
});

test('the ROI combobox matcher: default title pattern and opts override', () => {
  const { roiComboMatcher, defaults } = flows()._cartoFlows._internal;
  const m = roiComboMatcher({});
  assert.equal(m('ROI063'), true);
  assert.equal(m('Select ROI'), true);
  assert.equal(m('Select layer'), false);
  assert.equal(m('glomerulus_a'), false);
  assert.equal(String(defaults.roiTitlePattern), String(/^[A-Za-z]{2,6}\d{1,6}/));
  const custom = roiComboMatcher({ roiTitlePattern: /^glomerulus_/ });
  assert.equal(custom('glomerulus_a'), true);
});

test('listRoiTitles reads the fiber shape array and strips roi-bookmark-', async () => {
  const win = flows({
    _cartoFiber: {
      findShapeArray: () => [{ title: 'ROI001' }, { id: 'roi-bookmark-ROI002' }, { title: '' }],
    },
  });
  const res = plain(await win._cartoFlows.listRoiTitles({}));
  assert.equal(res.method, 'fiber');
  assert.deepEqual(res.titles, ['ROI001', 'ROI002']);
  assert.equal(res.count, 2);
});

test('listRoiTitles falls back to the combobox listbox when the fiber walk fails', async () => {
  let matcherSeen = null;
  const win = flows({
    _cartoFiber: { findShapeArray() { throw new Error('no shape array found'); } },
    _cartoUi: {
      listComboboxOptions(matcher) {
        matcherSeen = matcher;
        return Promise.resolve(['ROI001 Fully Loaded', 'Select ROI', 'HC002', '—']);
      },
    },
  });
  const res = plain(await win._cartoFlows.listRoiTitles({}));
  assert.equal(res.method, 'combobox');
  assert.deepEqual(res.titles, ['ROI001', 'HC002']);
  assert.match(res.fiberError, /no shape array/);
  assert.equal(typeof matcherSeen, 'function');
});

test('listRoiTitles uses opts.roiTitlePattern for other naming schemes', async () => {
  const win = flows({
    _cartoFiber: { findShapeArray() { throw new Error('no shape array found'); } },
    _cartoUi: { listComboboxOptions: () => Promise.resolve(['glom_01 Fully Loaded', 'ROI7']) },
  });
  const res = plain(await win._cartoFlows.listRoiTitles({ roiTitlePattern: /^glom_\d+/ }));
  assert.deepEqual(res.titles, ['glom_01']);
});

test('listRoiTitles fails only after both methods, with the no-reload rule', async () => {
  const win = flows({
    _cartoFiber: { findShapeArray() { throw new Error('no shape array found'); } },
    _cartoUi: { listComboboxOptions: () => Promise.reject(new Error('no combobox')) },
  });
  await rejectsWith(win._cartoFlows.listRoiTitles({}), /BOTH enumeration methods failed.*DO NOT reload/);
});

test('enterConditional refuses without a recorded SGE preload and on roi1 === roi2', () => {
  const win = flows();
  assert.throws(() => win._cartoFlows.enterConditional({ roi1: 'A1', roi2: 'A1', factorSet: 't1-f2' }),
    (e) => /collapses/.test(e.message));
  assert.throws(() => win._cartoFlows.enterConditional({ roi1: 'A1', roi2: 'B1', factorSet: 't1-f2' }),
    (e) => /no SGE preload recorded for A1, B1/.test(e.message));
});

test('roiCentroid averages the vertices of the named ROI', () => {
  const win = flows({
    _cartoFiber: {
      findShapeArray: () => [{
        title: 'ROI001',
        geometry: { geometry: { type: 'MultiPolygon', coordinates: [[[[0, 0], [2, 0], [2, 2], [0, 2]]]] } },
      }],
    },
  });
  assert.deepEqual(plain(win._cartoFlows.roiCentroid('ROI001')), { x: 1, y: 1, n_vertices: 4 });
  assert.equal(win._cartoFlows.roiCentroid('ROI404'), null);
});
