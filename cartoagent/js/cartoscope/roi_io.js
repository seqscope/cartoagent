/**
 * cartoagent — cartoagent/js/cartoscope/roi_io.js
 * CartoScope ROI I/O over the live browser session: upload (file-input
 * injection, optionally fetching the staged files from a loopback server),
 * GeoJSON FeatureCollection download (optionally saved as a local file), and
 * Manage-panel delete and rename. Public namespace: window._cartoRoiIo (the four
 * actions return Promises; duplicateTitles is synchronous).
 *
 * Status: checked live per FUNCTION; uploadRois only for a single-ROI call. This
 * header makes no claim about any one function: look it up in
 * skills/cartoscope-roi-geojson/reference/cartoagent/compat.md before calling it.
 *
 * CartoScope's Manage panel drives delete and rename. Delete used to write React
 * state directly and reported {deleted: 2} while deleting nothing, because the
 * build keeps ROI state in two stores and the dispatch reached only one. Both
 * functions therefore check their effect in the panel before resolving.
 *
 * Load order: fiber.js (uploadRois verification, duplicateTitles,
 * downloadRoisGeojson) and ui.js (deleteRois, renameRois) must be loaded BEFORE
 * calling those functions; a missing module throws a descriptive error at call
 * time.
 *
 * Session contract: the session must set
 *   window._cartoCatalog = { catalogId: '<Dataset id>', zoomLevel: <zoom> }
 * from the Sample's Dataset id from `cartoagent info`. uploadRois makes CartoScope
 * read the Dataset's own tiles for every new ROI, and downloadRoisGeojson reports
 * the ROIs of one Dataset, so both require opts.catalogId and throw when it
 * differs from window._cartoCatalog (a double-entry check: the caller states which
 * Dataset it thinks it is working on; the session states which one is loaded).
 * uploadRois also checks every ROI payload's own catalogId: CartoScope rejects a
 * mismatch with "Mismatch dataset id", and an ARRAY payload fails the same way
 * because catalogId is undefined on an array — one object per file, always.
 * deleteRois and renameRois take no catalogId: they act on whatever session is
 * loaded and gain no safety from a check they cannot enforce.
 *
 * Nothing here leaves the browser: uploads are page state until the user saves a
 * bookmark, opts.fetchFrom reads only from a loopback address, and opts.saveAs
 * writes to the user's own download folder.
 *
 * Provenance: earlier analysis code by the same author (not distributed) (itself consolidated
 * from earlier CartoScope skills by the same author (not distributed); see PROVENANCE.tsv.
 */
(function () {
  'use strict';

  var DEFAULTS = {
    // Upload dispatch interval, ms (measured: 2.5 s). Actual wall-clock throughput is ~5 s/ROI: CartoScope's synchronous
    // tile fetch + SGE computation adds ~2.5 s on top of the interval.
    intervalMs: 2500,
    // Post-dispatch verification (uploadRois): how long to wait for every
    // dispatched title to appear in the live shape array, and the poll step.
    verifyTimeoutMs: 8000,
    verifyPollMs: 250,
    // opts.fetchFrom: timeout for the manifest and for each ROI file, ms.
    fetchTimeoutMs: 15000
    // The Manage-panel functions take their own timeouts.
  };

  // File-input selector — MUST stay exactly this: CartoScope keeps
  // several hidden file inputs and the generic 'input[type="file"]' can resolve
  // to the alias-TSV input, making uploads fail SILENTLY (no error, no ROI).
  var FILE_INPUT_SELECTOR = 'input[type="file"][accept*=".geojson"]';

  function _requireCatalog(opts, fnName) {
    var cat = window._cartoCatalog;
    if (!cat || !cat.catalogId) {
      throw new Error('_cartoRoiIo.' + fnName + ': window._cartoCatalog is not set. Set it once ' +
        'per session from the Sample\'s Dataset id (cartoagent info), e.g. ' +
        'window._cartoCatalog = { catalogId: "<Dataset id>", zoomLevel: <zoom> }.');
    }
    var given = opts && opts.catalogId;
    if (!given) {
      throw new Error('_cartoRoiIo.' + fnName + ': opts.catalogId is required (double-entry ' +
        'check against window._cartoCatalog).');
    }
    if (given !== cat.catalogId) {
      throw new Error('_cartoRoiIo.' + fnName + ': catalogId mismatch — opts.catalogId="' + given +
        '" but the session declares window._cartoCatalog.catalogId="' + cat.catalogId +
        '". Refusing a cross-dataset operation.');
    }
    return cat;
  }

  function _requireFiber(fnName) {
    if (!window._cartoFiber) {
      throw new Error('_cartoRoiIo.' + fnName + ': fiber.js is not loaded — ' +
        'inject it (addScriptTag) before this operation.');
    }
    return window._cartoFiber;
  }

  function _requireUi(fnName) {
    if (!window._cartoUi) {
      throw new Error('_cartoRoiIo.' + fnName + ': ui.js is not loaded — ' +
        'inject it (addScriptTag) before this operation.');
    }
    return window._cartoUi;
  }

  function _opt(opts, key) {
    return opts && opts[key] != null ? opts[key] : DEFAULTS[key];
  }

  /**
   * uploadRois(rois, opts) → Promise<{uploaded, dispatched, attempted, missing,
   *                                   errors, verifyError?, elapsedS, perRoiS,
   *                                   fetched?}>
   *
   * Upload CartoScope-native single-ROI objects via programmatic file-input
   * injection: Blob → File → DataTransfer → 'change', one ROI per file (the
   * handler reads files[0] only), default 2.5 s dispatch interval
   * (opts.intervalMs; expect ~5 s/ROI wall-clock — see DEFAULTS note). The file
   * input is RE-QUERIED per dispatch: CartoScope consumes it per upload, and the
   * detached-node reuse was the measured cause of "20 dispatched, 1 landed".
   * Only a single-ROI call has been checked live: call it once per ROI and loop in
   * the caller until a batch call is confirmed (see the compat page).
   *
   * opts.fetchFrom: instead of passing `rois`, give the loopback URL of the
   * manifest.json that `cartoagent cartoscope stage` writes and
   * `cartoagent cartoscope serve` serves (http://127.0.0.1:<port>/manifest.json).
   * Pass `rois` as null. The manifest lists the per-ROI files ({files: [{path,
   * title, sha256, bytes}]}; `rois` or `items` in place of `files`, `file` or
   * `url` in place of `path`, and a bare array are accepted). Each file is fetched
   * from the same loopback origin, its sha256 and size checked when the manifest
   * states them, and parsed; then the payloads go through exactly the same
   * checks and dispatch as a `rois` array. opts.title (one title) or opts.titles
   * (several) picks entries; an unknown title rejects. Any URL that is not
   * http(s) on 127.0.0.1, localhost or [::1] rejects: this reads local files only
   * and never sends anything out. The result gains `fetched` (manifest URL and the
   * titles read).
   *
   * `dispatched` counts change events that fired; `uploaded` counts ROIs
   * VERIFIED in the live shape array (per-title count delta vs a pre-upload
   * snapshot, polled up to opts.verifyTimeoutMs) — a dispatch CartoScope
   * rejects internally is invisible to `errors`, so dispatch alone proves
   * nothing. Titles that never appear are listed in `missing`. When the shape
   * array is unreadable (fiber module absent), `uploaded`/`missing` are null
   * and `verifyError` says so — an explicit "not verified", never a fake count.
   *
   * Each element of `rois` must be a single object (NOT an array) shaped like
   * a per-ROI file of `cartoagent cartoscope stage` (roi.roi_doc):
   * { catalogId, expectedLoadingOption, zoomLevel, title, color,
   *   geometry: {type:'Feature', properties, geometry} }. All payloads are
   * validated upfront against opts.catalogId / window._cartoCatalog; any
   * mismatch rejects before the first dispatch.
   *
   * Preconditions (rejected with descriptive errors): ROI panel open (the
   * .geojson input exists only then) and the Dataset fully loaded (otherwise
   * CartoScope raises "Invalid dataset").
   */
  function uploadRois(rois, opts) {
    return Promise.resolve().then(function () {
      _requireCatalog(opts, 'uploadRois');
      if (!(opts && opts.fetchFrom)) return _dispatchRois(rois, opts, null);
      if (rois != null && !(Array.isArray(rois) && rois.length === 0)) {
        throw new Error('_cartoRoiIo.uploadRois: pass either rois or opts.fetchFrom, not both ' +
          '(use rois = null with opts.fetchFrom).');
      }
      return _fetchManifestRois(opts).then(function (got) {
        return _dispatchRois(got.rois, opts, got.fetched);
      });
    });
  }

  var LOOPBACK_HOSTS = ['127.0.0.1', 'localhost', '[::1]', '::1'];

  // Parse and check a URL: http(s) on a loopback host only, optionally the
  // same origin as `sameOrigin`. Throws a descriptive error otherwise.
  function _loopbackUrl(raw, base, sameOrigin) {
    var u;
    try { u = base ? new URL(raw, base) : new URL(raw); }
    catch (e) {
      throw new Error('_cartoRoiIo.uploadRois: "' + raw + '" is not a valid absolute URL.');
    }
    if ((u.protocol !== 'http:' && u.protocol !== 'https:') ||
        LOOPBACK_HOSTS.indexOf(u.hostname) < 0) {
      throw new Error('_cartoRoiIo.uploadRois: opts.fetchFrom must point at a loopback server ' +
        '(http://127.0.0.1:<port>/manifest.json from `cartoagent cartoscope serve`); got "' +
        u.href + '". Nothing is fetched from other hosts.');
    }
    if (sameOrigin && u.origin !== sameOrigin) {
      throw new Error('_cartoRoiIo.uploadRois: manifest entry "' + raw + '" resolves to ' +
        u.origin + ', not the manifest\'s origin ' + sameOrigin + '.');
    }
    return u;
  }

  function _fetchWithTimeout(url, timeoutMs) {
    if (typeof fetch !== 'function') {
      return Promise.reject(new Error('_cartoRoiIo.uploadRois: fetch() is not available here.'));
    }
    return new Promise(function (resolve, reject) {
      var done = false;
      var timer = setTimeout(function () {
        if (done) return;
        done = true;
        reject(new Error('_cartoRoiIo.uploadRois: no answer from ' + url + ' within ' +
          timeoutMs + 'ms — is `cartoagent cartoscope serve` running?'));
      }, timeoutMs);
      fetch(url, { cache: 'no-store' }).then(function (res) {
        if (done) return;
        done = true;
        clearTimeout(timer);
        if (!res.ok) {
          reject(new Error('_cartoRoiIo.uploadRois: GET ' + url + ' answered HTTP ' + res.status + '.'));
          return;
        }
        resolve(res);
      }, function (err) {
        if (done) return;
        done = true;
        clearTimeout(timer);
        reject(new Error('_cartoRoiIo.uploadRois: GET ' + url + ' failed: ' +
          String((err && err.message) || err) + ' (is `cartoagent cartoscope serve` running, ' +
          'and does it send the Access-Control-Allow-Private-Network header?)'));
      });
    });
  }

  function _manifestEntries(manifest) {
    var list = Array.isArray(manifest) ? manifest
      : (manifest && (manifest.files || manifest.rois || manifest.items));
    if (!Array.isArray(list) || list.length === 0) {
      throw new Error('_cartoRoiIo.uploadRois: the manifest lists no ROI files (expected ' +
        '{files: [{path, title, sha256, bytes}, ...]}).');
    }
    return list.map(function (e, i) {
      if (typeof e === 'string') return { path: e, title: null, sha256: null, bytes: null };
      var path = e && (e.path || e.file || e.url);
      if (!path) {
        throw new Error('_cartoRoiIo.uploadRois: manifest entry ' + i + ' has no path.');
      }
      return {
        path: path,
        title: e.title != null ? String(e.title) : null,
        sha256: e.sha256 || null,
        bytes: e.bytes != null ? Number(e.bytes) : null
      };
    });
  }

  function _hex(buffer) {
    var bytes = new Uint8Array(buffer);
    var out = '';
    for (var i = 0; i < bytes.length; i++) out += (bytes[i] < 16 ? '0' : '') + bytes[i].toString(16);
    return out;
  }

  function _sha256(buffer) {
    var subtle = (typeof crypto !== 'undefined' && crypto && crypto.subtle) || null;
    if (!subtle) return Promise.resolve(null);
    return subtle.digest('SHA-256', buffer).then(_hex);
  }

  /**
   * Fetch the manifest at opts.fetchFrom and every selected per-ROI file.
   * Resolves { rois: [parsed objects], fetched: {manifest, titles, checked} }.
   */
  function _fetchManifestRois(opts) {
    var timeoutMs = _opt(opts, 'fetchTimeoutMs');
    var manifestUrl;
    try { manifestUrl = _loopbackUrl(String(opts.fetchFrom)); }
    catch (e) { return Promise.reject(e); }
    var wanted = null;
    if (opts.title != null) wanted = [String(opts.title)];
    else if (Array.isArray(opts.titles)) wanted = opts.titles.map(String);

    return _fetchWithTimeout(manifestUrl.href, timeoutMs).then(function (res) {
      return res.json();
    }).then(function (manifest) {
      var entries = _manifestEntries(manifest);
      if (wanted) {
        var byTitle = {};
        entries.forEach(function (e) { if (e.title != null) byTitle[e.title] = e; });
        var unknown = wanted.filter(function (t) { return !byTitle[t]; });
        if (unknown.length) {
          throw new Error('_cartoRoiIo.uploadRois: title(s) not in the manifest: ' +
            unknown.join(', ') + '.');
        }
        entries = wanted.map(function (t) { return byTitle[t]; });
      }
      var urls = entries.map(function (e) {
        return _loopbackUrl(e.path, manifestUrl.href, manifestUrl.origin).href;
      });
      var rois = [];
      var checked = 0;
      return entries.reduce(function (chain, entry, i) {
        return chain.then(function () {
          return _fetchWithTimeout(urls[i], timeoutMs).then(function (res) {
            return res.arrayBuffer();
          }).then(function (buf) {
            if (entry.bytes != null && buf.byteLength !== entry.bytes) {
              throw new Error('_cartoRoiIo.uploadRois: ' + entry.path + ' is ' + buf.byteLength +
                ' bytes but the manifest says ' + entry.bytes + ' — re-run the stage step.');
            }
            return _sha256(buf).then(function (digest) {
              if (entry.sha256 && digest !== null) {
                if (digest !== String(entry.sha256).toLowerCase()) {
                  throw new Error('_cartoRoiIo.uploadRois: sha256 of ' + entry.path +
                    ' does not match the manifest — re-run the stage step.');
                }
                checked++;
              }
              var parsed;
              try { parsed = JSON.parse(new TextDecoder('utf-8').decode(buf)); }
              catch (e) {
                throw new Error('_cartoRoiIo.uploadRois: ' + entry.path + ' is not valid JSON: ' +
                  e.message);
              }
              if (entry.title != null && parsed && !Array.isArray(parsed) &&
                  parsed.title !== entry.title) {
                throw new Error('_cartoRoiIo.uploadRois: ' + entry.path + ' carries title "' +
                  parsed.title + '" but the manifest says "' + entry.title + '".');
              }
              rois.push(parsed);
            });
          });
        });
      }, Promise.resolve()).then(function () {
        return {
          rois: rois,
          fetched: {
            manifest: manifestUrl.href,
            titles: rois.map(function (r) { return r && r.title; }),
            sha256Checked: checked
          }
        };
      });
    });
  }

  // The dispatch loop shared by both input forms. `fetched` (or null) is copied
  // into the result.
  function _dispatchRois(rois, opts, fetched) {
    return new Promise(function (resolve, reject) {
      var fnName = 'uploadRois';
      _requireCatalog(opts, fnName);

      if (!Array.isArray(rois) || rois.length === 0) {
        reject(new Error('_cartoRoiIo.uploadRois: rois must be a non-empty array of ' +
          'CartoScope-native single-ROI objects.'));
        return;
      }
      for (var i = 0; i < rois.length; i++) {
        var r = rois[i];
        if (!r || typeof r !== 'object' || Array.isArray(r)) {
          reject(new Error('_cartoRoiIo.uploadRois: rois[' + i + '] is not a single ROI object. ' +
            'Arrays are rejected by CartoScope with "Mismatch dataset id" (catalogId is ' +
            'undefined on an array) — one object per file.'));
          return;
        }
        if (r.catalogId !== opts.catalogId) {
          reject(new Error('_cartoRoiIo.uploadRois: rois[' + i + '] (title "' + r.title +
            '") carries catalogId "' + r.catalogId + '" != opts.catalogId "' + opts.catalogId +
            '" — CartoScope would reject it with "Mismatch dataset id".'));
          return;
        }
        if (!r.title || !r.geometry) {
          reject(new Error('_cartoRoiIo.uploadRois: rois[' + i + '] is missing title and/or ' +
            'geometry.'));
          return;
        }
      }

      if (!document.querySelector(FILE_INPUT_SELECTOR)) {
        reject(new Error('_cartoRoiIo.uploadRois: no ' + FILE_INPUT_SELECTOR + ' in the DOM — ' +
          'open the ROI panel first (the .geojson input only exists while it is open).'));
        return;
      }

      // Pre-upload snapshot: uploads are verified by per-title count DELTA, so
      // a pre-existing same-titled ROI cannot mask a failed upload.
      var preCounts = null, preErr = null;
      try {
        preCounts = _titleCounts(_requireFiber(fnName).findShapeArray(opts));
      } catch (e) { preErr = e; }
      // Refuse to add to a session that already holds duplicate titles: this build
      // restores bookmarked ROIs as `roi-bookmark-<title>`, so same-titled ROIs share
      // a React key and the layer list duplicates their rows on EVERY re-render —
      // each upload adds a row (measured 2026-09-04). State is unaffected;
      // the session just becomes unreadable. Override with opts.allowDuplicateTitles.
      if (preCounts && !(opts && opts.allowDuplicateTitles)) {
        var dupTitles = Object.keys(preCounts).filter(function (t) { return preCounts[t] > 1; });
        if (dupTitles.length) {
          reject(new Error('_cartoRoiIo.uploadRois: the live session already holds duplicate ROI ' +
            'titles (' + dupTitles.join(', ') + ') and every upload multiplies their layer rows ' +
            'on this build. Start from a base without duplicates (the zero-ROI launch URL, or ' +
            'rename one of each pair in Manage) or pass opts.allowDuplicateTitles.'));
          return;
        }
      }

      var intervalMs = _opt(opts, 'intervalMs');
      var idx = 0;
      var errors = [];
      var start = Date.now();

      function finish() {
        var elapsedS = (Date.now() - start) / 1000;
        var out = {
          attempted: rois.length,
          dispatched: rois.length - errors.length,
          errors: errors,
          elapsedS: Number(elapsedS.toFixed(1)),
          perRoiS: Number((elapsedS / rois.length).toFixed(1))
        };
        if (fetched) out.fetched = fetched;
        if (preCounts === null) {
          out.uploaded = null;
          out.missing = null;
          out.verifyError = 'live state not checked: ' +
            String((preErr && preErr.message) || preErr);
          resolve(out);
          return;
        }
        var erroredIdx = {};
        for (var e2 = 0; e2 < errors.length; e2++) erroredIdx[errors[e2].index] = true;
        var wanted = {};
        for (var w = 0; w < rois.length; w++) {
          if (erroredIdx[w]) continue;
          wanted[rois[w].title] = (wanted[rois[w].title] || 0) + 1;
        }
        function measure() {
          var now = _titleCounts(_requireFiber(fnName).findShapeArray(opts));
          var verified = 0, missing = [];
          for (var t in wanted) {
            var got = (now[t] || 0) - (preCounts[t] || 0);
            if (got >= wanted[t]) { verified += wanted[t]; }
            else { verified += Math.max(0, got); missing.push(t); }
          }
          return { verified: verified, missing: missing };
        }
        _pollFor(function () {
          try {
            var m = measure();
            return m.missing.length === 0 ? m : null;
          } catch (e) { return null; }
        }, _opt(opts, 'verifyTimeoutMs'), _opt(opts, 'verifyPollMs')).then(function (ok) {
          try {
            var m = ok || measure();
            out.uploaded = m.verified;
            out.missing = m.missing;
          } catch (e) {
            out.uploaded = null;
            out.missing = null;
            out.verifyError = 'live state unreadable after dispatch: ' +
              String((e && e.message) || e);
          }
          resolve(out);
        });
      }

      function next() {
        if (idx >= rois.length) {
          finish();
          return;
        }
        var roi = rois[idx];
        try {
          // Re-query EVERY time: CartoScope consumes the input per upload, and
          // feeding the stale node dispatches into a detached element — the
          // measured "20 dispatched, 1 landed" false success.
          var input = document.querySelector(FILE_INPUT_SELECTOR);
          if (!input) {
            throw new Error('the ' + FILE_INPUT_SELECTOR + ' input disappeared mid-run ' +
              '(ROI panel closed?)');
          }
          var blob = new Blob([JSON.stringify(roi)], { type: 'application/json' });
          var file = new File([blob], roi.title + '.geojson', { type: 'application/json' });
          var dt = new DataTransfer();
          dt.items.add(file);
          input.files = dt.files;
          input.dispatchEvent(new Event('change', { bubbles: true }));
        } catch (e) {
          errors.push({ index: idx, title: roi.title, message: String(e && e.message || e) });
        }
        idx++;
        setTimeout(next, intervalMs);
      }

      next();
    });
  }

  /**
   * duplicateTitles(opts) → { title: count } for every title that occurs more than
   * once in the live shape array; {} when none (a zero-ROI session counts as none).
   * Run it BEFORE uploading onto a bookmark: see the guard in uploadRois.
   */
  function duplicateTitles(opts) {
    var shapes;
    try { shapes = _requireFiber('duplicateTitles').findShapeArray(opts); }
    catch (e) { if (/no shape array/.test(String(e && e.message))) return {}; throw e; }
    var counts = _titleCounts(shapes), dups = {};
    for (var t in counts) if (counts[t] > 1) dups[t] = counts[t];
    return dups;
  }

  function _titleCounts(shapes) {
    var counts = {};
    for (var i = 0; i < shapes.length; i++) {
      var t = shapes[i] && shapes[i].title;
      if (t != null) counts[t] = (counts[t] || 0) + 1;
    }
    return counts;
  }

  // Save `fc` as a local file through a Blob URL and a temporary <a download>.
  function _saveGeojson(fc, name) {
    var base = String(name).split(/[\\/]/).pop().replace(/[\u0000-\u001f]/g, '').trim();
    if (!base) throw new Error('_cartoRoiIo.downloadRoisGeojson: opts.saveAs is an empty file name.');
    if (!/\.(geo)?json$/i.test(base)) base += '.geojson';
    var text = JSON.stringify(fc);
    var blob = new Blob([text], { type: 'application/geo+json' });
    var href = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = href;
    a.download = base;
    a.style.display = 'none';
    document.body.appendChild(a);
    try {
      a.click();
    } finally {
      document.body.removeChild(a);
      setTimeout(function () { URL.revokeObjectURL(href); }, 1000);
    }
    return { saved: base, bytes: blob.size, features: fc.features.length };
  }

  /**
   * downloadRoisGeojson(opts) → Promise<FeatureCollection>
   *                             | Promise<{saved, bytes, features}> with opts.saveAs
   *
   * Read every ROI from the live session (via _cartoFiber.findShapeArray — the
   * ROI panel does NOT need to be open) and build a standard GeoJSON
   * FeatureCollection. Feature properties: { id (with any 'roi-bookmark-' prefix
   * stripped), title, color, status }; geometry unwrapped from CartoScope's
   * nested Feature ({...geometry.geometry} when present). Shapes without
   * geometry are skipped. Coordinates are map spatial units (µm), not lon/lat.
   * `cartoagent roi` commands read the result as a FeatureCollection of ROIs.
   *
   * Shape objects carrying their own catalogId are cross-checked against
   * opts.catalogId; any mismatch rejects (a different Dataset is loaded than the
   * caller believes).
   *
   * opts: { catalogId (required), saveAs, padTo=0, + findShapeArray opts
   * (depthCap, maxHops, minLength, predicate) passed through }.
   * saveAs: a file name (or true for '<catalogId>.rois.geojson'). The collection
   * is written as a Blob and saved through a temporary <a download> link, so the
   * browser puts it in the user's download folder (Playwright: catch it with
   * page.waitForEvent('download')). The promise then resolves a small summary
   * {saved, bytes, features} instead of the collection, which keeps large
   * sessions out of the agent's context. Directory parts are stripped from the
   * name and '.geojson' is appended when missing.
   * padTo > 0 (without saveAs) appends a `_pad` filler property so the serialized
   * result exceeds padTo characters, for agent harnesses that spill large results
   * to a file; the cartoscope-roi-geojson skill documents why and how to read it back.
   */
  function downloadRoisGeojson(opts) {
    return new Promise(function (resolve, reject) {
      var fnName = 'downloadRoisGeojson';
      try {
        _requireCatalog(opts, fnName);
        var fiber = _requireFiber(fnName);
        var shapes = fiber.findShapeArray(opts);

        var features = [];
        for (var i = 0; i < shapes.length; i++) {
          var r = shapes[i];
          if (!r.geometry) continue;
          if (r.catalogId && r.catalogId !== opts.catalogId) {
            reject(new Error('_cartoRoiIo.downloadRoisGeojson: loaded ROI "' + r.title +
              '" carries catalogId "' + r.catalogId + '" != opts.catalogId "' + opts.catalogId +
              '" — a different dataset is loaded than expected.'));
            return;
          }
          var geom = r.geometry.geometry || r.geometry;
          features.push({
            type: 'Feature',
            properties: {
              id: r.id ? String(r.id).replace(/^roi-bookmark-/, '') : r.title,
              title: r.title,
              color: r.color,
              status: r.status || null
            },
            geometry: { type: geom.type, coordinates: geom.coordinates }
          });
        }

        var fc = { type: 'FeatureCollection', features: features };
        if (opts && opts.saveAs) {
          resolve(_saveGeojson(fc, opts.saveAs === true
            ? opts.catalogId + '.rois.geojson' : String(opts.saveAs)));
          return;
        }
        var padTo = (opts && opts.padTo) || 0;
        if (padTo > 0) {
          var needed = padTo - JSON.stringify(fc).length;
          if (needed > 0) fc._pad = new Array(needed + 1).join('X');
        }
        resolve(fc);
      } catch (e) {
        reject(e);
      }
    });
  }

  // ===========================================================================
  // Manage-panel write path (replaces React state dispatch)
  //
  // Measured 2026-08-10 on the production build: the dispatch path reported
  // {deleted: 2, kept: 582} while both ROIs stayed on screen. This build keeps ROI
  // state in TWO places — the fiber shape array the layer list renders from, and
  // the Manage panel's own store — so writing one leaves the other authoritative
  // and the caller is told a lie. A UI action updates both.
  //
  // Because that failure was a FALSE SUCCESS, every function below re-reads the
  // panel after acting and resolves only on the observed effect. Neither takes
  // opts.catalogId: they make CartoScope read no Dataset tiles and embed no Dataset
  // id; they act on whatever session is loaded.
  // ===========================================================================

  var MANAGE_DELETE_ARIA = 'Delete selected ROIs';
  var MANAGE_RENAME_ARIA = 'Rename selected ROI';
  var MANAGE_CLIMB = 8;
  // Per-operation, never one shared list: a rename dialog that happens to carry a
  // Delete button must not be "confirmed" by clicking it.
  var CONFIRM_DELETE = ['Delete', 'Confirm', 'Yes', 'OK'];
  var CONFIRM_RENAME = ['Rename', 'Save', 'Confirm', 'OK', 'Yes'];

  function _delay(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  // Poll `probe` until truthy. Resolves with the probe value, or null on timeout —
  // callers decide whether a timeout is fatal, since the effect check does.
  function _pollFor(probe, timeoutMs, intervalMs) {
    var t0 = Date.now();
    return new Promise(function (resolve) {
      (function check() {
        var v = null;
        try { v = probe(); } catch (e) { v = null; }
        if (v) { resolve(v); return; }
        if (Date.now() - t0 > timeoutMs) { resolve(null); return; }
        setTimeout(check, intervalMs);
      })();
    });
  }

  /**
   * Locate the ROI Manage panel: the nearest ancestor of the "Delete selected
   * ROIs" action that also owns the ROI checkbox list. Content-addressed by
   * aria-label plus structure — never by position.
   *
   * Returns a Promise, because the panel can be briefly unreachable for a benign
   * reason: a dialog just confirmed (rename) leaves its backdrop over the panel
   * for an unmount frame or two. So this WAITS up to `panelReadyMs` for the panel
   * to become hit-testable instead of failing on the first frame — and if it never
   * does, it says which of the two causes it is (slid off-screen = drawer closed,
   * vs covered = a modal is still up), because the remedies differ.
   *
   * Presence is not enough: this build slides the closed drawer out of the
   * viewport rather than unmounting it, so `offsetParent` and
   * `getBoundingClientRect()` both report a closed panel as visible.
   */
  function _managePanel(fnName, opts) {
    return Promise.resolve().then(function () {
      var ui = _requireUi(fnName);
      var root = (opts && opts.root) || document;
      var panelReadyMs = (opts && opts.panelReadyMs) || 2500;
      var pollMs = (opts && opts.pollMs) || 150;
      var buttons = root.querySelectorAll('button');
      var action = null;
      for (var i = 0; i < buttons.length; i++) {
        if ((buttons[i].getAttribute('aria-label') || '') === MANAGE_DELETE_ARIA) {
          action = buttons[i];
          break;
        }
      }
      if (!action) {
        throw new Error('_cartoRoiIo.' + fnName + ': the ROI Manage panel is not mounted (no button ' +
          'with aria-label "' + MANAGE_DELETE_ARIA + '"). Open the ROI drawer and its Manage tab ' +
          'first: _cartoFlows.ensureRoiPanel({ tab: "Manage" }).');
      }

      return _pollFor(function () { return ui.isInteractable(action); }, panelReadyMs, pollMs)
        .then(function (ready) {
          if (!ready) {
            var r = action.getBoundingClientRect();
            var cx = r.left + r.width / 2;
            var offScreen = cx > window.innerWidth || cx < 0;
            var top = offScreen ? null : document.elementFromPoint(cx, r.top + r.height / 2);
            throw new Error('_cartoRoiIo.' + fnName + ': the Manage panel is mounted but not ' +
              'reachable after ' + panelReadyMs + 'ms — ' + (offScreen
                ? ('it is parked off-screen (centre x=' + Math.round(cx) + ', viewport ' +
                   window.innerWidth + '), i.e. the ROI drawer is CLOSED. Call ' +
                   '_cartoFlows.ensureRoiPanel({ tab: "Manage" }) first.')
                : ('something is covering it (topmost element at its centre: ' +
                   (top ? top.tagName + '.' + String(top.className || '').slice(0, 40) : 'none') +
                   '). Dismiss the open dialog/backdrop, then retry.')));
          }
          var panel = action;
          for (var c = 0; c < MANAGE_CLIMB && panel; c++) {
            if (panel.querySelectorAll('input[type="checkbox"]').length >= 3) break;
            panel = panel.parentElement;
          }
          if (!panel || panel.querySelectorAll('input[type="checkbox"]').length < 3) {
            throw new Error('_cartoRoiIo.' + fnName + ': found the Manage actions but no ROI ' +
              'checkbox list within ' + MANAGE_CLIMB + ' ancestors — the panel layout changed.');
          }
          return { panel: panel, actions: root, ui: ui };
        });
    });
  }

  function _manageAction(scope, aria, fnName) {
    var buttons = (scope || document).querySelectorAll('button');
    for (var i = 0; i < buttons.length; i++) {
      if ((buttons[i].getAttribute('aria-label') || '') === aria) return buttons[i];
    }
    throw new Error('_cartoRoiIo.' + fnName + ': no Manage action with aria-label "' + aria + '".');
  }

  // Row lookup by EXACT title: the childless leaf whose trimmed text equals the
  // title, climbed to the ancestor owning exactly one checkbox. Exact match, not
  // prefix — "ROI1" must never resolve to "ROI10". Ambiguity throws rather than
  // picking one, because both callers here are destructive.
  function _findManageRow(panel, title) {
    var leaves = panel.querySelectorAll('p, span, div');
    var rows = [];
    for (var i = 0; i < leaves.length; i++) {
      var leaf = leaves[i];
      if (leaf.children.length !== 0) continue;
      if ((leaf.textContent || '').trim() !== title) continue;
      var node = leaf;
      for (var c = 0; c < MANAGE_CLIMB && node && node !== panel; c++) {
        var boxes = node.querySelectorAll('input[type="checkbox"]');
        if (boxes.length === 1) {
          if (rows.indexOf(node) < 0) rows.push(node);
          break;
        }
        if (boxes.length > 1) break; // climbed past the row into the list
        node = node.parentElement;
      }
    }
    if (rows.length > 1) {
      throw new Error('_cartoRoiIo: "' + title + '" matches ' + rows.length + ' Manage rows — ' +
        'refusing to act on an ambiguous title.');
    }
    return rows[0] || null;
  }

  function _checkedCount(panel) {
    return panel.querySelectorAll('input[type="checkbox"]:checked').length;
  }

  function _boxCount(panel) {
    return panel.querySelectorAll('input[type="checkbox"]').length;
  }

  // Select exactly `rows`, refusing to start from a dirty selection — a
  // pre-existing tick would be swept into a delete the caller never asked for.
  function _selectRows(panel, rows, fnName) {
    var already = _checkedCount(panel);
    if (already !== 0) {
      throw new Error('_cartoRoiIo.' + fnName + ': ' + already + ' Manage rows are already ' +
        'selected. Refusing to act on a selection this call did not make — clear it first.');
    }
    for (var i = 0; i < rows.length; i++) {
      var box = rows[i].row.querySelector('input[type="checkbox"]');
      if (!box.checked) box.click();
    }
    for (var j = 0; j < rows.length; j++) {
      if (!rows[j].row.querySelector('input[type="checkbox"]').checked) {
        throw new Error('_cartoRoiIo.' + fnName + ': the checkbox for "' + rows[j].title +
          '" did not take the click — aborting before the destructive step.');
      }
    }
  }

  function _clearSelection(panel) {
    var boxes = panel.querySelectorAll('input[type="checkbox"]:checked');
    for (var i = 0; i < boxes.length; i++) boxes[i].click();
  }

  // Some Manage actions raise a confirm dialog; some act immediately. Click the
  // confirming button if one shows up, otherwise carry on — the effect check
  // downstream is what decides success either way.
  function _confirmIfPrompted(accepted, timeoutMs, pollMs) {
    return _pollFor(function () {
      var dialogs = document.querySelectorAll('[role="dialog"]');
      for (var i = 0; i < dialogs.length; i++) {
        var buttons = dialogs[i].querySelectorAll('button');
        for (var j = 0; j < buttons.length; j++) {
          var text = (buttons[j].textContent || '').trim();
          if (accepted.indexOf(text) >= 0) return buttons[j];
        }
      }
      return null;
    }, timeoutMs, pollMs).then(function (button) {
      if (button) button.click();
      return !!button;
    });
  }

  /**
   * deleteRois(titles, opts) → Promise<{deleted, notFound, confirmed}>
   *
   * Delete ROIs by EXACT title through the Manage panel, then PROVE it: resolves
   * only once every requested title is gone from the panel AND the row count has
   * dropped by exactly the number selected. The previous dispatch implementation
   * resolved on the write it issued, which is how it reported success while
   * deleting nothing.
   *
   * Rejects when no title matches (a silent no-op hides caller bugs); partial
   * matches proceed and report `notFound`.
   *
   * Deletions are session-only — a reload restores the bookmark's stored ROIs.
   *
   * Precondition: the ROI drawer's Manage tab is open
   * (`_cartoFlows.ensureRoiPanel({tab: 'Manage'})`). This function will not open
   * it: navigating the UI from inside a destructive call is how you delete in the
   * wrong session.
   *
   * opts: { verifyTimeoutMs=8000, confirmTimeoutMs=1500, pollMs=150, root }
   */
  function deleteRois(titles, opts) {
    var fnName = 'deleteRois';
    return Promise.resolve().then(function () {
      if (!Array.isArray(titles) || titles.length === 0) {
        throw new Error('_cartoRoiIo.deleteRois: titles must be a non-empty array of exact ROI titles.');
      }
      return _managePanel(fnName, opts);
    }).then(function (found) {
      var panel = found.panel;
      var verifyTimeoutMs = (opts && opts.verifyTimeoutMs) || 8000;
      var confirmTimeoutMs = (opts && opts.confirmTimeoutMs) || 1500;
      var pollMs = (opts && opts.pollMs) || 150;

      var rows = [];
      var notFound = [];
      var seen = {};
      for (var i = 0; i < titles.length; i++) {
        if (Object.prototype.hasOwnProperty.call(seen, titles[i])) continue;
        seen[titles[i]] = 1;
        var row = _findManageRow(panel, titles[i]);
        if (row) rows.push({ title: titles[i], row: row });
        else notFound.push(titles[i]);
      }
      if (rows.length === 0) {
        throw new Error('_cartoRoiIo.deleteRois: none of the ' + titles.length + ' titles exist in ' +
          'the Manage list — refusing a silent no-op. First missing: ' + notFound.slice(0, 5).join(', '));
      }

      var boxesBefore = _boxCount(panel);
      _selectRows(panel, rows, fnName);
      _manageAction(found.actions, MANAGE_DELETE_ARIA, fnName).click();

      return _confirmIfPrompted(CONFIRM_DELETE, confirmTimeoutMs, pollMs).then(function (confirmed) {
        return _pollFor(function () {
          for (var k = 0; k < rows.length; k++) {
            if (_findManageRow(panel, rows[k].title)) return null; // still listed
          }
          return (boxesBefore - _boxCount(panel)) === rows.length ? true : null;
        }, verifyTimeoutMs, pollMs).then(function (ok) {
          var stillListed = [];
          for (var k = 0; k < rows.length; k++) {
            if (_findManageRow(panel, rows[k].title)) stillListed.push(rows[k].title);
          }
          if (!ok) {
            throw new Error('_cartoRoiIo.deleteRois: clicked Delete' +
              (confirmed ? ' and confirmed' : '') + ' but the panel does not show the deletion ' +
              'after ' + verifyTimeoutMs + 'ms. Rows still listed: ' +
              (stillListed.join(', ') || 'none') + '; checkbox count ' + boxesBefore + ' → ' +
              _boxCount(panel) + ' (expected -' + rows.length + '). NOTHING is assumed deleted.');
          }
          // No `remaining` count: the panel's checkbox total includes its
          // select-all box, so any figure derived from it is off by one. Callers
          // that need a count ask _cartoFlows.listRoiTitles().
          return { deleted: rows.length, notFound: notFound, confirmed: confirmed };
        });
      });
    });
  }

  /**
   * renameRois(pairs, opts) → Promise<{results, summary}>
   *
   * Sequential rename through the Manage panel: select one row by exact title →
   * "Rename selected ROI" → set the input React-safely → confirm → verify the new
   * title is listed and the old one is gone. Selection is cleared after each pair,
   * so one failure cannot leak a tick into the next.
   *
   * Replaces the layer-row settings-popover path, which depended on a DOM-order
   * button index (`settingsButtonIndex`) and on the same split-store state the
   * delete bug came from. An unverified rename is reported as a failure: a
   * bookmark saved over a rename that did not land would persist the stale name.
   *
   * Renames are session-only — save a bookmark to persist them.
   *
   * Precondition: the Manage tab is open (see deleteRois).
   *
   * opts: { verifyTimeoutMs=8000, confirmTimeoutMs=1500, pollMs=150,
   *         inputTimeoutMs=3000, root }
   */
  function renameRois(pairs, opts) {
    var fnName = 'renameRois';
    return Promise.resolve().then(function () {
      if (!Array.isArray(pairs) || pairs.length === 0) {
        throw new Error('_cartoRoiIo.renameRois: pairs must be a non-empty array of {from, to}.');
      }
      for (var i = 0; i < pairs.length; i++) {
        if (!pairs[i] || !pairs[i].from || !pairs[i].to) {
          throw new Error('_cartoRoiIo.renameRois: pairs[' + i + '] must have non-empty {from, to}.');
        }
      }
      return _managePanel(fnName, opts);
    }).then(function (found) {
      var panel = found.panel;
      var ui = found.ui;
      var verifyTimeoutMs = (opts && opts.verifyTimeoutMs) || 8000;
      var confirmTimeoutMs = (opts && opts.confirmTimeoutMs) || 1500;
      var inputTimeoutMs = (opts && opts.inputTimeoutMs) || 3000;
      var pollMs = (opts && opts.pollMs) || 150;
      var results = [];

      function record(pair, fields) {
        var entry = { from: pair.from, to: pair.to };
        for (var k in fields) {
          if (Object.prototype.hasOwnProperty.call(fields, k)) entry[k] = fields[k];
        }
        results.push(entry);
      }

      function one(pair) {
        return Promise.resolve().then(function () {
          var row = _findManageRow(panel, pair.from);
          if (!row) throw new Error('no Manage row titled "' + pair.from + '"');
          _selectRows(panel, [{ title: pair.from, row: row }], fnName);
          _manageAction(found.actions, MANAGE_RENAME_ARIA, fnName).click();

          // The rename field is the visible text input carrying the old title.
          return _pollFor(function () {
            var inputs = document.querySelectorAll('input[type="text"], input:not([type])');
            for (var n = 0; n < inputs.length; n++) {
              if (inputs[n].offsetParent !== null && inputs[n].value === pair.from) return inputs[n];
            }
            return null;
          }, inputTimeoutMs, pollMs);
        }).then(function (input) {
          if (!input) throw new Error('rename input pre-filled with "' + pair.from + '" never appeared');
          ui.setReactInput(input, pair.to);
          return _confirmIfPrompted(CONFIRM_RENAME, confirmTimeoutMs, pollMs);
        }).then(function (confirmed) {
          return _pollFor(function () {
            return (_findManageRow(panel, pair.to) && !_findManageRow(panel, pair.from)) || null;
          }, verifyTimeoutMs, pollMs).then(function (ok) {
            if (!ok) {
              throw new Error('rename not observed in the panel after ' + verifyTimeoutMs + 'ms ' +
                '(new title listed: ' + !!_findManageRow(panel, pair.to) + ', old title still ' +
                'listed: ' + !!_findManageRow(panel, pair.from) + ')');
            }
            record(pair, { success: true, verified: true, confirmed: confirmed });
          });
        }).catch(function (e) {
          record(pair, { success: false, error: String((e && e.message) || e) });
        }).then(function () {
          // Always leave the panel unselected: _selectRows refuses to start dirty.
          try { _clearSelection(panel); } catch (e) { /* best effort */ }
          return _delay(pollMs);
        });
      }

      return pairs.reduce(function (chain, pair) {
        return chain.then(function () { return one(pair); });
      }, Promise.resolve()).then(function () {
        var ok = 0;
        for (var r = 0; r < results.length; r++) if (results[r].success) ok++;
        return {
          results: results,
          summary: { total: pairs.length, ok: ok, failed: pairs.length - ok }
        };
      });
    });
  }

  window._cartoRoiIo = {
    uploadRois: uploadRois,
    duplicateTitles: duplicateTitles,
    downloadRoisGeojson: downloadRoisGeojson,
    deleteRois: deleteRois,
    renameRois: renameRois
  };
})();
