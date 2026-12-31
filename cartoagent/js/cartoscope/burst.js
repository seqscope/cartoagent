/**
 * cartoagent — cartoagent/js/cartoscope/burst.js
 * Burst-draw support for CartoScope: install/uninstall a draw.selectionchange
 * listener that turns each completed (deselected) polygon into an uploaded ROI,
 * the lng/lat → spatial transform, and two verification tools (reference-ROI
 * drift measurement and an affine drift fit).
 * Public namespace: window._cartoBurst.
 *
 * Status: not yet checked live (node unit tests only). Look up the functions in
 * skills/cartoscope-roi-geojson/reference/cartoagent/compat.md and record the first live use
 * there.
 *
 * TRANSFORM. Mapbox Draw returns lng/lat; CartoScope stores ROIs in spatial µm.
 * CartoScope places 1 µm at 1 metre of Web Mercator (EPSG:3857), so the default
 * transform is the exact spherical Web-Mercator projection:
 *
 *   x = R·lng·π/180
 *   y = R·ln tan(π/4 + lat·π/360)        R = 6378137 m;  µm = EPSG:3857 metres
 *
 * and its inverse lng = x/R·180/π, lat = atan(sinh(y/R))·180/π (the formula used
 * to frame an ROI with map.jumpTo). y is computed as R·asinh(tan(lat·π/180)),
 * which is the same function written in a form that keeps full precision near the
 * origin (the ln-tan form loses about 1e-9 µm to rounding there).
 *
 * The exact transform needs no calibration and has no position-dependent drift.
 * An earlier version used a linear fit spatial = (lnglat + off) / scale whose
 * error grew with distance from the calibration point; that model is still
 * accepted as an override (opts.cal = {scale, offX, offY}), but this module
 * ships no constants for it. measureReferenceDrift and fitDriftAffine are kept to
 * VERIFY a session: draw a few reference ROIs with CartoScope's own Create, measure
 * their drift, and expect it to be close to zero; a clear affine trend means the
 * transform does not hold for this Dataset and should be reported.
 *
 *   drift per axis:  drift(sx, sy) = a + b_sx*sx + c_sy*sy   (least squares)
 *   correction:      corrected = spatial − drift(sx, sy)     (offline, if needed)
 *
 * Dependencies: fiber.js (findMapDraw, findShapeArray) is required by install()
 * and measureReferenceDrift(); roi_io.js (uploadRois) is required by install().
 * makeLnglatToSpatial, transformDrawGeom and fitDriftAffine are dependency-free.
 * Missing modules throw descriptive errors.
 *
 * Session contract: a session sets
 *   window._cartoCatalog = { catalogId: '<Dataset id>', zoomLevel: <zoom> }
 * from the Sample's Dataset id from `cartoagent info`. install() requires
 * opts.catalogId, throws on a mismatch with window._cartoCatalog, and stamps every
 * uploaded ROI with the session's catalogId and zoomLevel.
 *
 * Provenance: earlier analysis code by the same author (not distributed) (itself consolidated
 * from earlier CartoScope skills by the same author (not distributed); the exact
 * transform follows the Web-Mercator framing in the earlier analysis
 * js/playwright_percell_verify_setup.js. See PROVENANCE.tsv.
 */
(function () {
  'use strict';

  var DEFAULTS = {
    prefix: 'ROI',
    color: '#FF4444',
    padWidth: 3,
    refTitlePrefix: '#'
  };

  // WGS84 semi-major axis: the sphere radius of EPSG:3857.
  var EARTH_RADIUS_M = 6378137;
  var DEG = Math.PI / 180;

  function _requireCatalog(opts, fnName) {
    var cat = window._cartoCatalog;
    if (!cat || !cat.catalogId) {
      throw new Error('_cartoBurst.' + fnName + ': window._cartoCatalog is not set. Set it once ' +
        'per session from the Sample\'s Dataset id (cartoagent info), e.g. ' +
        'window._cartoCatalog = { catalogId: "<Dataset id>", zoomLevel: <zoom> }.');
    }
    if (!opts || !opts.catalogId) {
      throw new Error('_cartoBurst.' + fnName + ': opts.catalogId is required (double-entry ' +
        'check against window._cartoCatalog).');
    }
    if (opts.catalogId !== cat.catalogId) {
      throw new Error('_cartoBurst.' + fnName + ': catalogId mismatch — opts.catalogId="' +
        opts.catalogId + '" but the session declares "' + cat.catalogId +
        '". Refusing a cross-dataset operation.');
    }
    return cat;
  }

  function _requireModule(name, file, fnName) {
    if (!window[name]) {
      throw new Error('_cartoBurst.' + fnName + ': ' + file + ' is not loaded — inject it ' +
        '(addScriptTag) before this operation.');
    }
    return window[name];
  }

  function _validateCal(cal, fnName) {
    if (!cal || typeof cal.scale !== 'number' || cal.scale === 0 || !isFinite(cal.scale) ||
        typeof cal.offX !== 'number' || typeof cal.offY !== 'number') {
      throw new Error('_cartoBurst.' + fnName + ': opts.cal must be {scale, offX, offY} with ' +
        'finite numbers and scale != 0 (the linear override). Omit it to use the exact ' +
        'Web-Mercator transform.');
    }
    return cal;
  }

  function _pad(n, width) {
    var s = String(n);
    while (s.length < width) s = '0' + s;
    return s;
  }

  /**
   * makeLnglatToSpatial(cal?) → function(lng, lat) → [sx, sy]
   *
   * Build the Draw-coordinate transform. Without `cal` it is the exact
   * Web-Mercator projection (see the header): sx = R·lng·π/180,
   * sy = R·ln tan(π/4 + lat·π/360), R = 6378137, in µm (= EPSG:3857 metres).
   * With cal = {scale, offX, offY} it is the linear override
   * spatial = (lnglat + off) / scale (isotropic).
   *
   * The returned function carries:
   *   .inverse(sx, sy) → [lng, lat]   (exact: lng = sx/R·180/π,
   *                                     lat = atan(sinh(sy/R))·180/π)
   *   .model           'web-mercator' or 'linear-cal'
   */
  function makeLnglatToSpatial(cal) {
    var fwd, inv, model;
    if (cal == null) {
      model = 'web-mercator';
      fwd = function (lng, lat) {
        // R·asinh(tan φ) is R·ln tan(π/4 + φ/2) written to keep precision near 0.
        return [EARTH_RADIUS_M * lng * DEG, EARTH_RADIUS_M * Math.asinh(Math.tan(lat * DEG))];
      };
      inv = function (sx, sy) {
        return [sx / EARTH_RADIUS_M * 180 / Math.PI,
          Math.atan(Math.sinh(sy / EARTH_RADIUS_M)) * 180 / Math.PI];
      };
    } else {
      _validateCal(cal, 'makeLnglatToSpatial');
      model = 'linear-cal';
      fwd = function (lng, lat) {
        return [(lng + cal.offX) / cal.scale, (lat + cal.offY) / cal.scale];
      };
      inv = function (sx, sy) {
        return [sx * cal.scale - cal.offX, sy * cal.scale - cal.offY];
      };
    }
    fwd.inverse = inv;
    fwd.model = model;
    return fwd;
  }

  /**
   * transformDrawGeom(geom, toSpatial) → MultiPolygon (spatial units)
   *
   * Convert a Polygon or MultiPolygon fresh from Mapbox Draw (lng/lat rings)
   * into the MultiPolygon-in-µm form CartoScope stores. For a MultiPolygon input
   * only the first polygon is taken (Draw emits one polygon per completed shape).
   * toSpatial defaults to makeLnglatToSpatial() (exact Web-Mercator).
   */
  function transformDrawGeom(geom, toSpatial) {
    if (!geom || (geom.type !== 'Polygon' && geom.type !== 'MultiPolygon')) {
      throw new Error('_cartoBurst.transformDrawGeom: expected a Polygon or MultiPolygon ' +
        'from Mapbox Draw, got ' + (geom && geom.type ? geom.type : String(geom)) + '.');
    }
    if (toSpatial == null) toSpatial = makeLnglatToSpatial();
    if (typeof toSpatial !== 'function') {
      throw new Error('_cartoBurst.transformDrawGeom: toSpatial must be a function — build ' +
        'it with makeLnglatToSpatial().');
    }
    var rings = geom.type === 'Polygon' ? geom.coordinates : geom.coordinates[0];
    var newRings = rings.map(function (ring) {
      return ring.map(function (pt) { return toSpatial(pt[0], pt[1]); });
    });
    return { type: 'MultiPolygon', coordinates: [newRings] };
  }

  /**
   * install(opts) → { installed, next, color, max, transform }
   *
   * Install the burst-draw listener: on every draw.selectionchange that signals
   * a completed-and-deselected polygon (empty e.features with drawn features
   * present), transform the polygon via transformDrawGeom, name it
   * prefix + zero-padded counter, clear the draw canvas, and upload it as a
   * CartoScope-native ROI via _cartoRoiIo.uploadRois (one ROI per call; it
   * enforces the single-object payload and the .geojson-scoped file input).
   *
   * opts: { catalogId (required), nextNum (required int), prefix='ROI',
   *         color='#FF4444', max=Infinity, padWidth=3,
   *         cal (optional linear override; default exact Web-Mercator),
   *         intervalMs (uploadRois passthrough) }
   *
   * Preconditions: window._cartoCatalog carries catalogId and zoomLevel; the map
   * is fully loaded (findMapDraw throws otherwise) and the ROI panel is open — the
   * upload file input only exists while it is open; a closed panel surfaces as a
   * descriptive uploadRois rejection on the FIRST polygon (recorded in
   * state.errors and the console), so open the panel first.
   *
   * State lives at window._cartoBurstState (count, nextNum, errors, ...).
   * Re-installing uninstalls the previous listener first. A polygon left
   * unfinished by a previous session is cleared at install (deleteAll); the
   * lock flag swallows any selectionchange that fires during an upload. After a
   * reconnect, load the modules again and re-install with an updated nextNum.
   */
  function install(opts) {
    var fnName = 'install';
    var cat = _requireCatalog(opts, fnName);
    if (typeof cat.zoomLevel !== 'number' || !isFinite(cat.zoomLevel)) {
      throw new Error('_cartoBurst.install: window._cartoCatalog.zoomLevel is required — ' +
        'every uploaded ROI is stamped with it (the ROI zoom level of the Dataset).');
    }
    if (typeof opts.nextNum !== 'number' || !isFinite(opts.nextNum)) {
      throw new Error('_cartoBurst.install: opts.nextNum (integer) is required — take the ' +
        'highest number already used for the prefix (the Runbook\'s ROI files and the live ' +
        'session) plus one.');
    }
    var toSpatial = makeLnglatToSpatial(opts.cal != null ? opts.cal : null);
    var fiber = _requireModule('_cartoFiber', 'fiber.js', fnName);
    var roiIo = _requireModule('_cartoRoiIo', 'roi_io.js', fnName);

    uninstall(); // idempotent cleanup of any previous listener
    var md = fiber.findMapDraw(opts);

    var state = {
      active: true,
      locked: false,
      count: 0,
      nextNum: Math.floor(opts.nextNum),
      prefix: opts.prefix != null ? opts.prefix : DEFAULTS.prefix,
      color: opts.color != null ? opts.color : DEFAULTS.color,
      max: opts.max != null ? opts.max : Infinity,
      padWidth: opts.padWidth != null ? opts.padWidth : DEFAULTS.padWidth,
      catalogId: opts.catalogId,
      transform: toSpatial.model,
      errors: [],
      map: md.map,
      draw: md.draw,
      handler: null
    };

    md.draw.deleteAll(); // clear stale draw state from any previous session

    state.handler = function (e) {
      if (!state.active || state.locked) return;
      if (e && e.features && e.features.length > 0) return; // polygon still selected
      var drawn = state.draw.getAll();
      if (!drawn.features.length) return; // nothing drawn

      state.locked = true;
      var spatialGeom;
      try {
        spatialGeom = transformDrawGeom(drawn.features[0].geometry, toSpatial);
      } catch (err) {
        state.errors.push({ title: null, message: String((err && err.message) || err) });
        console.error('[cartoBurst] transform error:', err);
        state.locked = false;
        return;
      }

      // nextNum advances now (the number is claimed the moment we attempt it, so
      // a failure never silently reuses a title), but `count` is the count of
      // ROIs actually CREATED and is incremented only on success — otherwise a
      // failed upload both inflates the status report and consumes a slot
      // against `max`, letting later draws run past the configured maximum.
      var title = state.prefix + _pad(state.nextNum, state.padWidth);
      state.nextNum++;
      state.draw.deleteAll(); // clear the canvas immediately

      var roi = {
        catalogId: state.catalogId,
        expectedLoadingOption: 'all',
        zoomLevel: cat.zoomLevel,
        title: title,
        color: state.color,
        geometry: { type: 'Feature', properties: {}, geometry: spatialGeom }
      };
      console.log('[cartoBurst] uploading', title, '(' + (state.count + 1) + '/' +
        (state.max === Infinity ? 'unlimited' : state.max) + ')');
      roiIo.uploadRois([roi], { catalogId: state.catalogId, intervalMs: opts.intervalMs })
        .then(function (res) {
          var failed = !!(res.errors && res.errors.length) ||
            !!(res.missing && res.missing.length);
          if (failed) {
            if (res.errors) state.errors.push.apply(state.errors, res.errors);
            if (res.missing && res.missing.length) {
              state.errors.push({ title: title, message: 'not seen in the session after upload' });
            }
            console.error('[cartoBurst] upload reported errors for ' + title +
              ' — NOT counted toward max.');
          } else {
            state.count++;
            console.log('[cartoBurst]', title, 'registered');
          }
          if (state.count >= state.max) {
            console.log('[cartoBurst] reached max (' + state.max + ') — uninstalling.');
            uninstall();
          }
          state.locked = false;
        }, function (err) {
          state.errors.push({ title: title, message: String((err && err.message) || err) });
          console.error('[cartoBurst] upload error for ' + title +
            ' — NOT counted toward max:', err);
          state.locked = false;
        });
    };

    md.map.on('draw.selectionchange', state.handler);
    window._cartoBurstState = state;
    return {
      installed: true,
      next: state.prefix + _pad(state.nextNum, state.padWidth),
      color: state.color,
      max: state.max === Infinity ? 'unlimited' : state.max,
      transform: state.transform
    };
  }

  /**
   * uninstall() → { stopped, count, errors } | { stopped:false, count:0, note }
   *
   * Remove the burst listener, clear the draw canvas, and report how many ROIs
   * this burst session created (plus any accumulated per-ROI errors). Safe to
   * call when nothing is installed (typed no-op result, never a throw).
   */
  function uninstall() {
    var state = window._cartoBurstState;
    if (!state) return { stopped: false, count: 0, note: 'no burst listener installed' };
    state.active = false;
    if (state.map && state.handler) {
      state.map.off('draw.selectionchange', state.handler);
    }
    if (state.draw) {
      try { state.draw.deleteAll(); } catch (e) { /* draw already torn down */ }
    }
    window._cartoBurstState = null;
    return { stopped: true, count: state.count, errors: state.errors };
  }

  /**
   * status() → { active, count, next, max, errors, transform } | { active:false, count:0 }
   *
   * Read-only peek at the live burst session (for progress checks between
   * draws). `errors` is a COUNT here; uninstall() returns the messages.
   */
  function status() {
    var state = window._cartoBurstState;
    if (!state) return { active: false, count: 0 };
    return {
      active: state.active,
      count: state.count,
      next: state.prefix + _pad(state.nextNum, state.padWidth),
      max: state.max === Infinity ? 'unlimited' : state.max,
      errors: state.errors.length,
      transform: state.transform
    };
  }

  /**
   * measureReferenceDrift(opts) → [{ title, sx, sy, dx_um, dy_um, matchedSource }]
   *
   * VERIFICATION. Measure the rendering drift at each reference ROI created with
   * CartoScope's own Create in THIS session: compare the lng/lat centroid
   * CartoScope actually renders (the ROI's non-bookmark MapLibre source,
   * s-roi-<uuid>) with the lng/lat predicted by pushing its stored spatial
   * centroid through the inverse transform. Matching is by exact vertex count +
   * nearest predicted position in lng/lat (geometric, no screen pixels).
   * dx_um/dy_um are the drifts in µm (rendered position mapped forward minus the
   * stored centroid). With the exact transform they should be close to zero;
   * feed the array to fitDriftAffine to look for a trend.
   *
   * opts: { cal (optional linear override, as install), refPredicate (default:
   *         title starts with '#' — CartoScope's auto-assigned names; pass a
   *         predicate for user-named references), map (optional override),
   *         + findShapeArray passthrough opts }
   *
   * Throws when no shapes match the predicate, when the session has no
   * non-bookmark s-roi-* sources (bookmark-restored ROIs render from
   * s-roi-bookmark-* sources and carry no measurable drift), and when nothing
   * matches by vertex count.
   */
  function measureReferenceDrift(opts) {
    var fnName = 'measureReferenceDrift';
    var fiber = _requireModule('_cartoFiber', 'fiber.js', fnName);
    var toSpatial = makeLnglatToSpatial(opts && opts.cal != null ? opts.cal : null);
    var predicate = (opts && opts.refPredicate) || function (s) {
      return typeof s.title === 'string' && s.title.charAt(0) === DEFAULTS.refTitlePrefix;
    };

    var shapes = fiber.findShapeArray(opts);
    var refs = [];
    for (var i = 0; i < shapes.length; i++) {
      if (shapes[i].geometry && predicate(shapes[i])) refs.push(shapes[i]);
    }
    if (refs.length === 0) {
      throw new Error('_cartoBurst.measureReferenceDrift: no reference ROIs matched the ' +
        'predicate (default: title starting with "' + DEFAULTS.refTitlePrefix + '"). Create ' +
        '~5 reference ROIs via standard Create in THIS session, or pass opts.refPredicate.');
    }

    var map = (opts && opts.map) || fiber.findMapDraw(opts).map;
    var sources = map.getStyle().sources;
    var candidates = [];
    Object.keys(sources).forEach(function (id) {
      if (id.indexOf('s-roi-') !== 0 || id.indexOf('bookmark') >= 0) return;
      var g = sources[id].data && sources[id].data.geometry;
      if (!g || !g.coordinates) return;
      var ring = g.type === 'MultiPolygon' ? g.coordinates[0][0] : g.coordinates[0];
      var lngSum = 0, latSum = 0;
      for (var v = 0; v < ring.length; v++) { lngSum += ring[v][0]; latSum += ring[v][1]; }
      candidates.push({
        id: id, lng: lngSum / ring.length, lat: latSum / ring.length, nVerts: ring.length
      });
    });
    if (candidates.length === 0) {
      throw new Error('_cartoBurst.measureReferenceDrift: no non-bookmark s-roi-* MapLibre ' +
        'sources found — reference ROIs must be created in this browser session (not restored ' +
        'from a bookmark; restored ROIs render from s-roi-bookmark-* and have no drift).');
    }

    var out = [];
    refs.forEach(function (s) {
      var g = (s.geometry && s.geometry.geometry) || s.geometry;
      var ring = g.type === 'MultiPolygon' ? g.coordinates[0][0] : g.coordinates[0];
      var sxSum = 0, sySum = 0;
      for (var v = 0; v < ring.length; v++) { sxSum += ring[v][0]; sySum += ring[v][1]; }
      var sx = sxSum / ring.length, sy = sySum / ring.length;
      var pred = toSpatial.inverse(sx, sy);
      var best = null, bestDist = Infinity;
      candidates.forEach(function (c) {
        if (c.nVerts !== ring.length) return;
        var d = Math.sqrt(Math.pow(c.lng - pred[0], 2) + Math.pow(c.lat - pred[1], 2));
        if (d < bestDist) { bestDist = d; best = c; }
      });
      if (!best) return; // no source with the same vertex count — skip this ref
      var rendered = toSpatial(best.lng, best.lat);
      out.push({
        title: s.title, sx: sx, sy: sy,
        dx_um: rendered[0] - sx,
        dy_um: rendered[1] - sy,
        matchedSource: best.id
      });
    });
    if (out.length === 0) {
      throw new Error('_cartoBurst.measureReferenceDrift: none of the ' + refs.length +
        ' reference ROIs matched a MapLibre source by vertex count — were they drawn in ' +
        'this session? (Edited/simplified geometry changes the vertex count.)');
    }
    return out;
  }

  /**
   * fitDriftAffine(refs) → { fitDx: {a, b_sx, c_sy}, fitDy: {a, b_sx, c_sy}, nRefs }
   *
   * VERIFICATION. Least-squares fit of the position-dependent drift model, one
   * 3-parameter affine per axis: drift = a + b_sx*sx + c_sy*sy. Input is the
   * array from measureReferenceDrift (sx, sy, dx_um, dy_um per point). Minimum 3
   * points (exactly determined); 5+ spanning the drawn extent recommended. The
   * correction, if one is ever needed, is the NEGATIVE of the fitted drift.
   * Pure function — no browser dependencies.
   *
   * Normal equations solved by Cramer's rule on coordinates centred at their
   * mean (for conditioning) and mapped back. Collinear or coincident references
   * throw instead of returning NaN or huge coefficients.
   */
  function fitDriftAffine(refs) {
    if (!Array.isArray(refs) || refs.length < 3) {
      throw new Error('_cartoBurst.fitDriftAffine: need >= 3 reference points (5+ spanning ' +
        'the drawn extent recommended); got ' + (Array.isArray(refs) ? refs.length : 0) + '.');
    }
    function det3(m) {
      return m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
           - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
           + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
    }
    var n = refs.length, mx = 0, my = 0;
    for (var i = 0; i < n; i++) {
      if (typeof refs[i].sx !== 'number' || !isFinite(refs[i].sx) ||
          typeof refs[i].sy !== 'number' || !isFinite(refs[i].sy)) {
        throw new Error('_cartoBurst.fitDriftAffine: refs[' + i + '] needs finite sx and sy — ' +
          'pass the array from measureReferenceDrift.');
      }
      mx += refs[i].sx / n;
      my += refs[i].sy / n;
    }
    function solve(field) {
      var XtX = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
      var Xty = [0, 0, 0];
      for (var i = 0; i < n; i++) {
        var row = [1, refs[i].sx - mx, refs[i].sy - my];
        var y = refs[i][field];
        if (typeof y !== 'number' || !isFinite(y)) {
          throw new Error('_cartoBurst.fitDriftAffine: refs[' + i + '].' + field +
            ' is not a finite number — pass the array from measureReferenceDrift.');
        }
        for (var j = 0; j < 3; j++) {
          Xty[j] += row[j] * y;
          for (var k = 0; k < 3; k++) XtX[j][k] += row[j] * row[k];
        }
      }
      var D = det3(XtX);
      // Relative singularity test: after centring, XtX = diag(n, Sxx, Syy) plus
      // the Sxy cross term, and D = n·(Sxx·Syy − Sxy²). Collinear points make
      // the bracket vanish up to rounding, so compare it with Sxx·Syy.
      var scale = XtX[0][0] * XtX[1][1] * XtX[2][2];
      if (!isFinite(D) || !(scale > 0) || Math.abs(D) <= 1e-10 * scale) {
        throw new Error('_cartoBurst.fitDriftAffine: singular normal matrix — reference ROIs ' +
          'are collinear or coincident; spread them across the drawn extent.');
      }
      var beta = [];
      for (var col = 0; col < 3; col++) {
        var M = [XtX[0].slice(), XtX[1].slice(), XtX[2].slice()];
        for (var r2 = 0; r2 < 3; r2++) M[r2][col] = Xty[r2];
        beta.push(det3(M) / D);
      }
      // Back from centred coordinates: a + b(sx − mx) + c(sy − my).
      return { a: beta[0] - beta[1] * mx - beta[2] * my, b_sx: beta[1], c_sy: beta[2] };
    }
    return { fitDx: solve('dx_um'), fitDy: solve('dy_um'), nRefs: n };
  }

  window._cartoBurst = {
    makeLnglatToSpatial: makeLnglatToSpatial,
    transformDrawGeom: transformDrawGeom,
    install: install,
    uninstall: uninstall,
    status: status,
    measureReferenceDrift: measureReferenceDrift,
    fitDriftAffine: fitDriftAffine
  };
})();
