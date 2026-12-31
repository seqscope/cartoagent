/**
 * cartoagent — cartoagent/js/cartoscope/fiber.js
 * The one React-fiber DFS, the one MUI DataGrid apiRef walk and the map/draw
 * duck-typing for CartoScope browser sessions. Public namespace: window._cartoFiber.
 *
 * Status: findShapeArray, gridApi and findMapDraw were each checked live on the
 * 2026-08-10 CartoScope build (new ROI toolbar). The per-function record is
 * skills/cartoscope-roi-geojson/reference/cartoagent/compat.md; re-check after a CartoScope
 * release.
 *
 * Every traversal constant below is a fallback measured on one CartoScope build,
 * not an API contract, and every one can be overridden through `opts`. Every
 * function throws a descriptive Error when nothing matches instead of returning
 * undefined; gridApi also returns a typed {status:'empty'} result when grids exist
 * but hold no rows yet (wait and retry).
 *
 * Loading: Playwright `addScriptTag({path})` or paste into the console. Load this
 * file BEFORE roi_io.js, flows.js and burst.js, which use it. The functions here
 * are synchronous reads; the write layer in _cartoRoiIo returns Promises.
 *
 * Session contract: a session sets
 *   window._cartoCatalog = { catalogId: '<Dataset id>', zoomLevel: <zoom> }
 * from the Sample's Dataset id from `cartoagent info` (and the ROI zoom level).
 * This read-only module does not check it; the writes in roi_io.js and burst.js
 * reject on a mismatch.
 *
 * Provenance: earlier analysis code by the same author (not distributed) (itself consolidated from
 * earlier CartoScope skills by the same author (not distributed); see PROVENANCE.tsv.
 */
(function () {
  'use strict';

  var DEFAULTS = {
    // Fiber DFS depth cap. Earlier variants used 80, 100 and 200; 200 covers all of them.
    depthCap: 200,
    // st.next hook hops per fiber node. Variants used 40 and 50; raise opts.maxHops
    // to 50 if a deep hook chain needs it.
    maxHops: 40,
    // Candidate array length guard. Variants used >10, >3, >0 and >=1. >=1 is the
    // loosest that still works: the predicate does the real discrimination.
    minLength: 1,
    // .return hops from a .MuiDataGrid-root element up to memoizedProps.apiRef.
    // Variants used 25 and 30; 30 covers both.
    returnDepth: 30,
    // Map/draw duck-typing walk depth.
    mapDrawDepthCap: 120
  };

  var COMPAT = 'skills/cartoscope-roi-geojson/reference/cartoagent/compat.md';

  function _opt(opts, key) {
    return opts && opts[key] != null ? opts[key] : DEFAULTS[key];
  }

  function _rootFiber(opts) {
    var rootEl = (opts && opts.rootElement) || document.getElementById('root');
    if (!rootEl) {
      throw new Error('_cartoFiber: #root element not found — is this a CartoScope page?');
    }
    var key = Object.keys(rootEl).find(function (k) {
      return k.indexOf('__reactContainer$') === 0;
    });
    if (!key) {
      throw new Error('_cartoFiber: no __reactContainer$ key on #root — React 18 ' +
        'createRoot fiber not found (page still loading, or the build changed; see ' + COMPAT + ').');
    }
    return rootEl[key];
  }

  // Default shape predicate: the strict check (geometry and title). A looser
  // predicate (geometry || name || coordinates || type === 'Feature') can be
  // passed as opts.predicate.
  function _defaultShapePredicate(item) {
    return !!(item && typeof item === 'object' && item.geometry && item.title);
  }

  /**
   * Shared DFS over React hook states. Collects ALL candidate shape arrays
   * (deduplicated by reference identity) together with the owning hook's
   * dispatch function when present. No early return: ambiguity must be
   * detectable so callers can fail loudly instead of silently picking one.
   * Child AND sibling recursion both consume one depth unit.
   */
  function _collectShapeArrays(opts) {
    var depthCap = _opt(opts, 'depthCap');
    var maxHops = _opt(opts, 'maxHops');
    var minLength = _opt(opts, 'minLength');
    var predicate = (opts && opts.predicate) || _defaultShapePredicate;
    var candidates = [];

    function existing(arr) {
      for (var i = 0; i < candidates.length; i++) {
        if (candidates[i].array === arr) return candidates[i];
      }
      return null;
    }

    function walk(node, depth) {
      if (!node || depth > depthCap) return;
      var st = node.memoizedState;
      var hop = 0;
      while (st && hop < maxHops) {
        var val = st.memoizedState;
        if (Array.isArray(val) && val.length >= minLength && predicate(val[0])) {
          var dispatch = (st.queue && typeof st.queue.dispatch === 'function')
            ? st.queue.dispatch : null;
          var entry = existing(val);
          if (!entry) {
            candidates.push({ array: val, dispatch: dispatch });
          } else if (!entry.dispatch && dispatch) {
            entry.dispatch = dispatch;
          }
        }
        st = st.next;
        hop++;
      }
      walk(node.child, depth + 1);
      walk(node.sibling, depth + 1);
    }

    walk(_rootFiber(opts), 0);
    return candidates;
  }

  function _describeCandidates(candidates) {
    return candidates.map(function (c) {
      var f = c.array[0] || {};
      return '{len:' + c.array.length +
        ', first:{title:' + JSON.stringify(f.title === undefined ? null : f.title) +
        ', keys:[' + Object.keys(f).slice(0, 6).join(',') + ']}' +
        (c.dispatch ? ', dispatch:yes' : ', dispatch:no') + '}';
    }).join('; ');
  }

  /**
   * findShapeArray(opts) → Array (the live ROI/shape state array)
   *
   * React-18 __reactContainer$ DFS for the hook-state array whose first element
   * satisfies the shape predicate (default: .geometry && .title).
   *
   * opts: { depthCap=200, maxHops=40, minLength=1, predicate, rootElement }
   *
   * Throws on zero candidates AND on several distinct candidates: it never picks
   * one silently. A session with no ROI yet (for example a fresh launch URL) has
   * no shape array, which reads as "not found": callers that count ROIs should
   * treat that error as zero.
   */
  function findShapeArray(opts) {
    var candidates = _collectShapeArrays(opts);
    if (candidates.length === 0) {
      throw new Error('_cartoFiber.findShapeArray: no shape array found in the fiber tree. ' +
        'Ensure ROIs are loaded (bookmark restored or ROI drawn) and the map has finished ' +
        'loading. If ROIs are visibly present, the build may have changed — tune ' +
        'opts.{depthCap,maxHops,minLength,predicate} (see ' + COMPAT + ').');
    }
    if (candidates.length > 1) {
      throw new Error('_cartoFiber.findShapeArray: ' + candidates.length +
        ' distinct candidate shape arrays found — refusing to pick one silently. ' +
        'Tighten opts.predicate or opts.minLength. Candidates: ' +
        _describeCandidates(candidates));
    }
    return candidates[0].array;
  }

  /**
   * RETIRED — _shapeDispatch(opts) → { shapes: Array, dispatch: Function }
   *
   * No caller since deleteRois moved to the Manage panel; kept only as a
   * documented fallback, off the public namespace. Writing React state through a
   * hook's dispatch is fragile: the dispatch version of deleteRois reported
   * {deleted:2} while both ROIs stayed on screen, because CartoScope keeps ROI
   * state in two stores. Do not call it from skills or new code.
   */
  function _shapeDispatch(opts) {
    var withDispatch = _collectShapeArrays(opts).filter(function (c) { return !!c.dispatch; });
    if (withDispatch.length === 0) {
      throw new Error('_cartoFiber(internal).shapeDispatch: no shape-array hook with a ' +
        'dispatch function found. Ensure ROIs are loaded; if they are, the hook layout ' +
        'may have changed (see ' + COMPAT + ').');
    }
    if (withDispatch.length > 1) {
      throw new Error('_cartoFiber(internal).shapeDispatch: ' + withDispatch.length +
        ' dispatch-bearing shape arrays found — refusing to pick one silently. ' +
        'Candidates: ' + _describeCandidates(withDispatch));
    }
    return { shapes: withDispatch[0].array, dispatch: withDispatch[0].dispatch };
  }

  // Grid presets: identify MUI DataGrids by FIRST-ROW COLUMN SHAPE, never by DOM
  // index (grids remount on tab switches and panel changes).
  var GRID_PRESETS = {
    roiEnrichment: function (row) { return !!row && ('roiCount' in row); },   // ROI Gene/Factor View
    conditional: function (row) { return !!row && ('roi1Count' in row); },    // Compare > Conditional
    factorOverview: function (row) { return !!row && ('alias' in row) && ('topN' in row); },
    geneOverview: function (row) { return !!row && ('gene' in row) && ('gn' in row); }
  };

  function _apiRefOf(gridEl, returnDepth) {
    var key = Object.keys(gridEl).find(function (k) {
      return k.indexOf('__reactFiber$') === 0;
    });
    if (!key) return null;
    var node = gridEl[key];
    for (var d = 0; d < returnDepth && node; d++) {
      if (node.memoizedProps && node.memoizedProps.apiRef && node.memoizedProps.apiRef.current) {
        return node.memoizedProps.apiRef.current;
      }
      node = node.return;
    }
    return null;
  }

  /**
   * gridApi(matcher, opts) →
   *   { status:'ok', api, element, rowsCount, firstRow }   — exactly one grid matches
   *   { status:'empty', gridsPresent, gridsWithApi, gridsEmpty, note }
   *       — grid(s) present but no rows yet (loading): a defined state, so callers
   *         wait and retry instead of misidentifying. Not an error.
   *
   * matcher: preset name ('roiEnrichment' | 'conditional' | 'factorOverview' |
   * 'geneOverview') or a function(firstRow, api, gridEl) → boolean.
   * opts: { returnDepth=30, rootElement }
   *
   * Throws when: no grids on the page; no apiRef reachable; several grids match;
   * or grids have data but none match (the message lists the first-row shapes
   * seen). The fiber key is resolved per element. Grids are matched by column
   * shape only, never by on-screen position.
   */
  function gridApi(matcher, opts) {
    var returnDepth = _opt(opts, 'returnDepth');
    var scope = (opts && opts.rootElement) || document;
    var fn, label;
    if (typeof matcher === 'function') {
      fn = matcher;
      label = matcher.name || '<custom matcher>';
    } else if (typeof matcher === 'string') {
      fn = GRID_PRESETS[matcher];
      label = matcher;
      if (!fn) {
        throw new Error('_cartoFiber.gridApi: unknown preset "' + matcher + '". Known presets: ' +
          Object.keys(GRID_PRESETS).join(', ') + ' — or pass a function(firstRow, api, gridEl).');
      }
    } else {
      throw new Error('_cartoFiber.gridApi: matcher must be a preset name or a function.');
    }

    var grids = scope.querySelectorAll('.MuiDataGrid-root');
    if (grids.length === 0) {
      throw new Error('_cartoFiber.gridApi: no .MuiDataGrid-root on the page — open the ' +
        'panel whose grid you need before extracting.');
    }

    var matches = [];
    var empties = 0;
    var withApi = 0;
    var shapesSeen = [];
    for (var i = 0; i < grids.length; i++) {
      var api = _apiRefOf(grids[i], returnDepth);
      if (!api) continue;
      withApi++;
      if (api.getRowsCount() === 0) { empties++; continue; }
      var ids = api.getAllRowIds();
      var first = api.getRow(ids[0]);
      shapesSeen.push(Object.keys(first || {}).join(','));
      if (fn(first, api, grids[i])) {
        matches.push({ api: api, element: grids[i], rowsCount: api.getRowsCount(), firstRow: first });
      }
    }

    if (matches.length === 1) {
      return {
        status: 'ok',
        api: matches[0].api,
        element: matches[0].element,
        rowsCount: matches[0].rowsCount,
        firstRow: matches[0].firstRow
      };
    }
    if (matches.length > 1) {
      throw new Error('_cartoFiber.gridApi: ' + matches.length + ' grids match "' + label +
        '" — refusing to pick one silently. Scope with opts.rootElement or use a stricter matcher.');
    }
    if (empties > 0) {
      return {
        status: 'empty',
        api: null,
        element: null,
        gridsPresent: grids.length,
        gridsWithApi: withApi,
        gridsEmpty: empties,
        note: 'grid present but empty/loading — wait and retry (typed state, not an error)'
      };
    }
    if (withApi === 0) {
      throw new Error('_cartoFiber.gridApi: ' + grids.length + ' grid element(s) present but no ' +
        'apiRef reachable within ' + returnDepth + ' .return hops — raise opts.returnDepth, or ' +
        'the MUI/React build changed (see ' + COMPAT + ').');
    }
    throw new Error('_cartoFiber.gridApi: ' + withApi + ' grid(s) with data, none match "' + label +
      '". First-row shapes seen: [' + shapesSeen.join(' | ') + ']');
  }

  /**
   * findMapDraw(opts) → { map, draw }
   *
   * Duck-typed search for the MapLibre GL map instance (getZoom/on/getCanvas) and
   * the Draw control (getAll/deleteAll/add) through fiber refs and hook states.
   * They are not window globals. First match wins. Returns the pair and does not
   * cache it on window; callers cache it if they need to.
   *
   * opts: { mapDrawDepthCap=120, maxHops=40, rootElement }
   *
   * Throws (naming the missing handle) while the map is still loading — wait
   * until the zoom indicator shows a number, then retry.
   */
  function findMapDraw(opts) {
    var depthCap = _opt(opts, 'mapDrawDepthCap');
    var maxHops = _opt(opts, 'maxHops');
    var map = null;
    var draw = null;

    function consider(v) {
      if (!v || typeof v !== 'object') return;
      if (!map && typeof v.getZoom === 'function' && typeof v.on === 'function' &&
          typeof v.getCanvas === 'function') {
        map = v;
      }
      if (!draw && typeof v.getAll === 'function' && typeof v.deleteAll === 'function' &&
          typeof v.add === 'function') {
        draw = v;
      }
    }

    function walk(node, depth) {
      if (!node || depth > depthCap || (map && draw)) return;
      if (node.ref && node.ref.current) consider(node.ref.current);
      var st = node.memoizedState;
      var hop = 0;
      while (st && hop < maxHops) {
        var v = st.memoizedState;
        if (v) {
          consider(v);
          if (v.current) consider(v.current);
        }
        st = st.next;
        hop++;
      }
      walk(node.child, depth + 1);
      if (!map || !draw) walk(node.sibling, depth + 1);
    }

    walk(_rootFiber(opts), 0);

    if (!map && !draw) {
      throw new Error('_cartoFiber.findMapDraw: neither map nor draw control found — the map ' +
        'is likely still loading. Wait until the zoom indicator shows a number, then retry.');
    }
    if (!map) {
      throw new Error('_cartoFiber.findMapDraw: draw control found but no map instance — ' +
        'unexpected state; raise opts.mapDrawDepthCap or see ' + COMPAT + '.');
    }
    if (!draw) {
      throw new Error('_cartoFiber.findMapDraw: map found but no draw control — the draw ' +
        'plugin may not be initialized yet; retry after the map fully loads.');
    }
    return { map: map, draw: draw };
  }

  window._cartoFiber = {
    findShapeArray: findShapeArray,
    gridApi: gridApi,
    findMapDraw: findMapDraw
  };

  // RETIRED: not part of the public API and not a general write primitive (see
  // _shapeDispatch above). The Manage panel (roi_io.deleteRois) is the successor.
  window.__cartoFiberInternal = { shapeDispatch: _shapeDispatch };
})();
