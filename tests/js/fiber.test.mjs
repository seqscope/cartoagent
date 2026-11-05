import test from 'node:test';
import assert from 'node:assert/strict';
import { loadModules, fakeDocument, fakeElement, plain, throwsWith } from './harness.mjs';

// A fake React-18 root: #root carries __reactContainer$<id> → fiber nodes whose
// memoizedState chains hold the hook states.
function hook(value, next = null, dispatch = null) {
  return { memoizedState: value, next, queue: dispatch ? { dispatch } : null };
}

function pageWith(fiberRoot, extraSelectors = {}) {
  const root = fakeElement('div');
  root['__reactContainer$abc'] = fiberRoot;
  return loadModules(['fiber'], { document: fakeDocument({ ids: { root }, selectors: extraSelectors }) });
}

const SHAPES = [{ title: 'ROI001', geometry: {} }, { title: 'ROI002', geometry: {} }];

test('findShapeArray finds the one hook array of titled geometries', () => {
  const child = { memoizedState: hook(42, hook(SHAPES)), child: null, sibling: null };
  const win = pageWith({ memoizedState: hook('x'), child, sibling: null });
  const arr = win._cartoFiber.findShapeArray();
  assert.equal(arr, SHAPES);
});

test('findShapeArray refuses to pick between two candidate arrays', () => {
  const other = [{ title: 'A', geometry: {} }];
  const child = { memoizedState: hook(SHAPES), child: null, sibling: { memoizedState: hook(other) } };
  const win = pageWith({ memoizedState: null, child });
  throwsWith(() => win._cartoFiber.findShapeArray(), /2 distinct candidate shape arrays/);
});

test('findShapeArray says "no shape array" on an empty session and without #root', () => {
  const win = pageWith({ memoizedState: hook([]), child: null });
  throwsWith(() => win._cartoFiber.findShapeArray(), /no shape array found/);
  const bare = loadModules(['fiber']);
  throwsWith(() => bare._cartoFiber.findShapeArray(), /#root element not found/);
});

test('gridApi matches a preset by first-row columns and reports an empty grid as a state', () => {
  function grid(rows) {
    const el = fakeElement('div');
    const api = {
      getRowsCount: () => rows.length,
      getAllRowIds: () => rows.map((_, i) => i),
      getRow: (i) => rows[i],
    };
    el['__reactFiber$q'] = { memoizedProps: {}, return: { memoizedProps: { apiRef: { current: api } } } };
    return el;
  }
  const win = loadModules(['fiber'], {
    document: fakeDocument({ selectors: { '.MuiDataGrid-root': [grid([{ id: 1, roi1Count: 3 }]), grid([{ gene: 'A', gn: 1 }])] } }),
  });
  const res = win._cartoFiber.gridApi('conditional');
  assert.equal(res.status, 'ok');
  assert.deepEqual(plain(res.firstRow), { id: 1, roi1Count: 3 });
  throwsWith(() => win._cartoFiber.gridApi('roiEnrichment'), /none match "roiEnrichment"/);
  throwsWith(() => win._cartoFiber.gridApi('nope'), /unknown preset/);

  win.document.selectors['.MuiDataGrid-root'] = [grid([])];
  assert.equal(win._cartoFiber.gridApi('conditional').status, 'empty');
});
