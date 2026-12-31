/**
 * cartoagent — cartoagent/js/cartoscope/ui.js
 * Content-based UI helpers for CartoScope: tabs, comboboxes, layer rows, popover
 * backdrops, load-status polling, React-safe input setting.
 * Public namespace: window._cartoUi.
 *
 * Status: checked live per FUNCTION. Some exports were checked on a named
 * CartoScope build and the rest are untried; this header makes no claim about any
 * one of them. Look up the function you are about to call in
 * skills/cartoscope-roi-geojson/reference/cartoagent/compat.md.
 *
 * Rule: no pixel coordinates. Elements are selected by role, accessible label,
 * text content and document structure only. Earlier versions gated on
 * getBoundingClientRect() x/y windows and clicked the wrong panel when the layout
 * moved. Several content matches throw a descriptive error with an opts.root
 * escape hatch, never a silent first pick (except findButtonByLabel, documented).
 *
 * Promises: helpers that must wait (combobox select, option listing, layer
 * select, load polling) return Promises and reject with descriptive Errors;
 * instant lookups are synchronous.
 *
 * No dependencies: load before or after fiber.js (roi_io.js and flows.js need
 * both).
 *
 * Provenance: earlier analysis code by the same author (not distributed) (itself consolidated from
 * earlier CartoScope skills by the same author (not distributed); see PROVENANCE.tsv.
 */
(function () {
  'use strict';

  var DEFAULTS = {
    pollIntervalMs: 200,
    settleMs: 500,
    timeoutMs: 10000,
    loadedTimeoutMs: 30000,
    loadedPollMs: 500,
    eyeIndex: 3,
    minRowButtons: 4,
    rowClimb: 4
  };

  function _opt(opts, key) {
    return opts && opts[key] != null ? opts[key] : DEFAULTS[key];
  }

  function _scope(opts) {
    return (opts && opts.root) || document;
  }

  // "Is it in the layout tree?" — NOT "can the user see it?". Deliberately loose:
  // callers such as the ROI layer-row lookup must still find rows that sit
  // off-screen behind a closed drawer. When the question is "can I click this
  // right now", use isInteractable instead.
  function _visible(el) {
    return !!el && el.offsetParent !== null;
  }

  /**
   * isInteractable(el) → boolean
   *
   * True only if `el` is on-screen AND is the topmost element at its own centre.
   *
   * Why this exists (measured 2026-08-11 against the production build): CartoScope
   * keeps the ROI drawer MOUNTED when closed and slides it off-screen to the right
   * — with the drawer visibly shut, its Manage button still reported
   * `offsetParent` set, `visibility: visible`, and a 71 px-wide rect, at x = 1376
   * in a 1200 px viewport. Every presence-style probe therefore answers "open"
   * for a closed drawer. Hit-testing the centre point is the signal that tracked
   * reality, and it catches two more cases for free: a covering modal returns the
   * overlay, an off-screen element returns null.
   *
   * Forces layout — probe once per decision, not once per row inside a loop.
   */
  function isInteractable(el) {
    if (!el) return false;
    var r = el.getBoundingClientRect();
    if (!r.width || !r.height) return false;
    var cx = r.left + r.width / 2;
    var cy = r.top + r.height / 2;
    if (cx < 0 || cy < 0 || cx > window.innerWidth || cy > window.innerHeight) return false;
    var top = document.elementFromPoint(cx, cy);
    return !!top && (top === el || el.contains(top) || top.contains(el));
  }

  function _text(el) {
    return (el.textContent || '').trim();
  }

  function _poll(probe, timeoutMs, intervalMs) {
    return new Promise(function (resolve, reject) {
      var t0 = Date.now();
      (function check() {
        var v;
        try { v = probe(); } catch (e) { reject(e); return; }
        if (v) { resolve(v); return; }
        if (Date.now() - t0 > timeoutMs) {
          reject(new Error('_cartoUi: timed out after ' + timeoutMs + 'ms waiting for: ' +
            (probe.name || probe.toString().slice(0, 80))));
          return;
        }
        setTimeout(check, intervalMs);
      })();
    });
  }

  function _openMuiSelect(el) {
    el.dispatchEvent(new MouseEvent('mousedown', {
      bubbles: true, cancelable: true, view: window, button: 0
    }));
  }

  /**
   * findTab(name, opts) → Element   /   clickTab(name, opts) → {clicked, tag, role}
   *
   * Find a tab-like control by accessible name, in three tiers (first non-empty
   * tier wins): (1) [role="tab"] whose aria-label or text equals `name`;
   * (2) visible <button> whose aria-label or text equals `name`; (3) any visible
   * LEAF element (no child elements) whose text equals `name` — the leaf
   * constraint avoids clicking text-containing wrapper divs. More than one match
   * in the winning tier throws (an earlier version's silent wrong-panel failure);
   * pass opts.root (e.g. the ROI drawer element) to scope the search.
   *
   * Replaces an earlier pixel gate (x beyond 800 within a 100-200 y window)
   * that kept "Factor View" clicks inside the ROI panel — use opts.root now.
   */
  function findTab(name, opts) {
    var root = _scope(opts);
    var tiers = [[], [], []];
    var i, el, aria;

    var tabs = root.querySelectorAll('[role="tab"]');
    for (i = 0; i < tabs.length; i++) {
      el = tabs[i];
      if (!_visible(el)) continue;
      aria = el.getAttribute('aria-label') || '';
      if (aria === name || _text(el) === name) tiers[0].push(el);
    }
    var buttons = root.querySelectorAll('button');
    for (i = 0; i < buttons.length; i++) {
      el = buttons[i];
      if (!_visible(el)) continue;
      aria = el.getAttribute('aria-label') || '';
      if (aria === name || _text(el) === name) tiers[1].push(el);
    }
    var leaves = root.querySelectorAll('p, span, div, li, a');
    for (i = 0; i < leaves.length; i++) {
      el = leaves[i];
      if (!_visible(el) || el.children.length !== 0) continue;
      if (_text(el) === name) tiers[2].push(el);
    }

    for (i = 0; i < tiers.length; i++) {
      if (tiers[i].length === 1) return tiers[i][0];
      if (tiers[i].length > 1) {
        throw new Error('_cartoUi.findTab: ' + tiers[i].length + ' elements match "' + name +
          '" (tier ' + (i + 1) + ': ' + ['role=tab', 'button', 'leaf text'][i] +
          ') — refusing to pick one silently. Scope with opts.root (e.g. the panel/drawer element).');
      }
    }
    throw new Error('_cartoUi.findTab: no visible tab/button/leaf element with accessible ' +
      'name or exact text "' + name + '"' + (opts && opts.root ? ' inside the given opts.root' : '') +
      '. Is the right panel open?');
  }

  function clickTab(name, opts) {
    var el = findTab(name, opts);
    el.click();
    return { clicked: true, tag: el.tagName.toLowerCase(), role: el.getAttribute('role') || null };
  }

  /**
   * findButtonByLabel(sub, opts) → Element | null (only with opts.optional)
   *
   * Visible <button> whose aria-label CONTAINS `sub` (substring match is
   * load-bearing: 'Toggle ROI drawer' must match aria-label
   * 'Toggle ROI drawer to create'). First match wins — preserved from all three
   * earlier versions, which used first-match presence checks. With
   * opts.optional=true returns null instead of throwing (sources used the
   * null return as an is-the-drawer-open probe).
   */
  function findButtonByLabel(sub, opts) {
    var buttons = _scope(opts).querySelectorAll('button');
    for (var i = 0; i < buttons.length; i++) {
      if (!_visible(buttons[i])) continue;
      if ((buttons[i].getAttribute('aria-label') || '').indexOf(sub) >= 0) return buttons[i];
    }
    if (opts && opts.optional) return null;
    throw new Error('_cartoUi.findButtonByLabel: no visible button with aria-label containing "' +
      sub + '". Pass {optional:true} to probe presence without throwing.');
  }

  /**
   * findComboboxes(matcher, opts) → Element[] (document order; may be empty)
   *
   * All [role="combobox"] elements outside .MuiDataGrid-root (the structural
   * exclusion keeps DataGrid pagination combos out — retained from every source
   * variant) whose text satisfies `matcher` (RegExp, string substring, or
   * function(text, el) → boolean; omit to take all).
   *
   * DOCUMENT ORDER replaces an earlier getBoundingClientRect() y-sort for
   * stacked combos (ROI1 above ROI2): vertically stacked MUI selects appear in
   * DOM order. Callers index explicitly ([0]=first/upper, [1]=second/lower).
   *
   * Replaces earlier pixel-window finders (x/y ranges per panel). Content
   * matchers (/ROI\d+/, 'Select ROI', /^\d+$/) are now the ONLY discriminators.
   */
  function findComboboxes(matcher, opts) {
    var combos = _scope(opts).querySelectorAll('[role="combobox"]');
    var out = [];
    var test;
    if (matcher == null) {
      test = function () { return true; };
    } else if (typeof matcher === 'function') {
      test = matcher;
    } else if (typeof matcher === 'string') {
      test = function (t) { return t.indexOf(matcher) >= 0; };
    } else if (matcher instanceof RegExp) {
      test = function (t) { return matcher.test(t); };
    } else {
      throw new Error('_cartoUi.findComboboxes: matcher must be a RegExp, string, function, or omitted.');
    }
    for (var i = 0; i < combos.length; i++) {
      var c = combos[i];
      if (c.closest('.MuiDataGrid-root')) continue;
      if (test(_text(c), c)) out.push(c);
    }
    return out;
  }

  /**
   * selectComboboxOption(target, optionText, opts) → Promise<{selected, comboText}>
   *
   * Open a MUI Select via synthetic mousedown, poll for [role="option"] entries,
   * click the one matching optionText, settle. `target` is an Element, or a
   * matcher passed to findComboboxes — in matcher form, multiple matching combos
   * REQUIRE opts.index (0-based, document order); ambiguity without it rejects.
   *
   * opts: { exact=false, index, timeoutMs=10000, settleMs=500, root }
   * opts.exact=true matches option text with === (REQUIRED for numeric factor
   * ids — substring matching lets "1" hit "113"; sources used exact match there).
   *
   * The MUI Select listbox is NOT virtualized: once open it renders ALL options,
   * so scanning [role="option"] is complete (unlike the virtualized sidebar).
   */
  function selectComboboxOption(target, optionText, opts) {
    var timeoutMs = _opt(opts, 'timeoutMs');
    var settleMs = _opt(opts, 'settleMs');
    var pollMs = _opt(opts, 'pollIntervalMs');
    var exact = !!(opts && opts.exact);

    return new Promise(function (resolve, reject) {
      var combo;
      if (target && target.nodeType === 1) {
        combo = target;
      } else {
        var matches = findComboboxes(target, opts);
        if (matches.length === 0) {
          reject(new Error('_cartoUi.selectComboboxOption: no combobox matches the given ' +
            'matcher. Is the right panel/tab open?'));
          return;
        }
        if (matches.length > 1 && !(opts && opts.index != null)) {
          reject(new Error('_cartoUi.selectComboboxOption: ' + matches.length + ' comboboxes ' +
            'match — pass opts.index (0-based, document order) to disambiguate.'));
          return;
        }
        combo = matches[(opts && opts.index) || 0];
        if (!combo) {
          reject(new Error('_cartoUi.selectComboboxOption: opts.index ' + opts.index +
            ' out of range (' + matches.length + ' matches).'));
          return;
        }
      }

      _openMuiSelect(combo);
      _poll(function findOption() {
        var options = document.querySelectorAll('[role="option"]');
        for (var i = 0; i < options.length; i++) {
          var t = _text(options[i]);
          if (exact ? t === optionText : t.indexOf(optionText) >= 0) return options[i];
        }
        return null;
      }, timeoutMs, pollMs).then(function (option) {
        var selectedText = _text(option);
        option.click();
        setTimeout(function () {
          resolve({ selected: selectedText, comboText: _text(combo) });
        }, settleMs);
      }, function () {
        reject(new Error('_cartoUi.selectComboboxOption: no [role=option] ' +
          (exact ? 'exactly matching' : 'containing') + ' "' + optionText + '" appeared within ' +
          timeoutMs + 'ms after opening the combobox.'));
      });
    });
  }

  /**
   * listComboboxOptions(target, opts) → Promise<string[]>
   *
   * Open a combobox, read ALL option texts (the listbox is not virtualized —
   * unlike the sidebar ROI list, which renders only ~15-20 entries), close with
   * Escape. Use for complete ROI enumeration when fiber access fails
   * ("Method B" of listRoiTitles). Returns raw option texts; callers filter/parse.
   *
   * opts: { index, settleMs=500, timeoutMs=10000, root }
   */
  function listComboboxOptions(target, opts) {
    var timeoutMs = _opt(opts, 'timeoutMs');
    var pollMs = _opt(opts, 'pollIntervalMs');

    return new Promise(function (resolve, reject) {
      var combo;
      if (target && target.nodeType === 1) {
        combo = target;
      } else {
        var matches = findComboboxes(target, opts);
        if (matches.length === 0) {
          reject(new Error('_cartoUi.listComboboxOptions: no combobox matches the given ' +
            'matcher — ensure the panel is open (e.g. ROI panel in single-ROI mode).'));
          return;
        }
        if (matches.length > 1 && !(opts && opts.index != null)) {
          reject(new Error('_cartoUi.listComboboxOptions: ' + matches.length + ' comboboxes ' +
            'match — pass opts.index (0-based, document order).'));
          return;
        }
        combo = matches[(opts && opts.index) || 0];
      }

      _openMuiSelect(combo);
      _poll(function optionsRendered() {
        var options = document.querySelectorAll('[role="option"]');
        return options.length > 0 ? options : null;
      }, timeoutMs, pollMs).then(function (options) {
        var texts = [];
        for (var i = 0; i < options.length; i++) texts.push(_text(options[i]));
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        resolve(texts);
      }, function () {
        reject(new Error('_cartoUi.listComboboxOptions: no [role=option] entries appeared ' +
          'within ' + timeoutMs + 'ms — combobox may be empty or did not open.'));
      });
    });
  }

  /**
   * selectLayer(layerName, opts) → Promise<{status, option?}>
   *
   * Set a panel's "Select layer" dropdown (e.g. the ROI panel Factor View layer
   * picker, which defaults to empty each session) to the option containing
   * `layerName` (pass the Model's factor-set layer name from `cartoagent info` — never
   * hard-coded here). Resolves {status:'selected', option} on success, or the
   * typed {status:'placeholder-not-found'} when no placeholder element exists —
   * usually meaning the layer is already selected (then nothing is done).
   *
   * opts: { placeholder='Select layer', settleMs=500, timeoutMs=10000, root }
   *
   * Replaces an earlier x>1000 pixel gate with an exact placeholder-text match
   * (ambiguity throws; scope with opts.root).
   */
  function selectLayer(layerName, opts) {
    var placeholder = (opts && opts.placeholder) || 'Select layer';

    return new Promise(function (resolve, reject) {
      var root = _scope(opts);
      var leaves = root.querySelectorAll('div, span, p');
      var found = [];
      for (var i = 0; i < leaves.length; i++) {
        var el = leaves[i];
        if (!_visible(el) || el.children.length !== 0) continue;
        if (_text(el) === placeholder) found.push(el);
      }
      if (found.length === 0) {
        resolve({
          status: 'placeholder-not-found',
          note: 'no visible "' + placeholder + '" element — the layer may already be selected'
        });
        return;
      }
      if (found.length > 1) {
        reject(new Error('_cartoUi.selectLayer: ' + found.length + ' elements show "' +
          placeholder + '" — scope with opts.root.'));
        return;
      }
      selectComboboxOption(found[0], layerName, opts).then(function (r) {
        resolve({ status: 'selected', option: r.selected });
      }, reject);
    });
  }

  /**
   * findLayerRow(viewButtonText, opts) → Element | null (only with opts.optional)
   *
   * Locate a sidebar layer row by the exact text of its view button (e.g.
   * 'Factor View'): ascend from that button until an ancestor contains at least
   * opts.minRowButtons (default 4: view / trash / settings / eye) buttons. This
   * STRUCTURAL identification replaces an earlier x<200 "left sidebar" pixel
   * gate — scope with opts.root if the same button text exists elsewhere.
   * Presence probe for layer-verification checks: pass {optional:true}.
   */
  function findLayerRow(viewButtonText, opts) {
    var minRowButtons = _opt(opts, 'minRowButtons');
    var rowClimb = _opt(opts, 'rowClimb');
    var root = _scope(opts);
    var buttons = root.querySelectorAll('button');
    var anchors = [];
    for (var i = 0; i < buttons.length; i++) {
      if (_visible(buttons[i]) && _text(buttons[i]) === viewButtonText) anchors.push(buttons[i]);
    }
    var rows = [];
    for (var a = 0; a < anchors.length; a++) {
      var node = anchors[a].parentElement;
      for (var d = 0; d < rowClimb && node; d++) {
        if (node.querySelectorAll('button').length >= minRowButtons) {
          if (rows.indexOf(node) < 0) rows.push(node);
          break;
        }
        node = node.parentElement;
      }
    }
    if (rows.length === 1) return rows[0];
    if (rows.length > 1) {
      throw new Error('_cartoUi.findLayerRow: ' + rows.length + ' layer rows anchor a "' +
        viewButtonText + '" button — scope with opts.root.');
    }
    if (opts && opts.optional) return null;
    throw new Error('_cartoUi.findLayerRow: no layer row with a visible "' + viewButtonText +
      '" button and >= ' + minRowButtons + ' row buttons. Is the layer loaded and the sidebar open? ' +
      'Pass {optional:true} to probe without throwing.');
  }

  /**
   * toggleLayerEye(viewButtonText, opts) → {toggled, index, buttons, fallback?}
   *
   * Click the visibility (eye) toggle in a layer row. Row buttons are taken in
   * DOM ORDER (replacing an earlier getBoundingClientRect() x-sort): index
   * opts.eyeIndex (default 3 — view=0, trash=1, settings=2, eye=3), with the
   * source's second-to-last fallback when fewer buttons render.
   */
  function toggleLayerEye(viewButtonText, opts) {
    var eyeIndex = _opt(opts, 'eyeIndex');
    var row = findLayerRow(viewButtonText, opts);
    var all = row.querySelectorAll('button');
    var buttons = [];
    for (var i = 0; i < all.length; i++) {
      if (_visible(all[i])) buttons.push(all[i]);
    }
    if (buttons.length > eyeIndex) {
      buttons[eyeIndex].click();
      return { toggled: true, index: eyeIndex, buttons: buttons.length };
    }
    if (buttons.length >= 3) {
      buttons[buttons.length - 2].click();
      return { toggled: true, index: buttons.length - 2, buttons: buttons.length, fallback: true };
    }
    throw new Error('_cartoUi.toggleLayerEye: layer row for "' + viewButtonText + '" has only ' +
      buttons.length + ' visible buttons — cannot locate the eye toggle.');
  }

  /**
   * dismissBackdrop(opts) → {present, dismissed}
   *
   * Close an open MUI popover/modal by clicking its (invisible) backdrop — per
   * earlier sessions, "the only reliable method" for the layer-settings popover.
   * Opportunistic: returns a typed result instead of throwing when nothing is
   * open (sources always guarded with `if (modal)`).
   *
   * opts: { selector='.MuiPopover-root.MuiModal-root' }
   */
  function dismissBackdrop(opts) {
    var selector = (opts && opts.selector) || '.MuiPopover-root.MuiModal-root';
    var modal = document.querySelector(selector);
    if (!modal) return { present: false, dismissed: false };
    var backdrop = modal.querySelector('.MuiBackdrop-root');
    if (!backdrop) return { present: true, dismissed: false };
    backdrop.click();
    return { present: true, dismissed: true };
  }

  /**
   * waitFullyLoaded(opts) → Promise<{loaded, elapsedMs, timedOut?}>
   *
   * Poll until an element announces the load status (default: a visible leaf
   * p/span/div with exact trimmed text 'Fully Loaded'). Timing out resolves the
   * TYPED {loaded:false, timedOut:true} — earlier versions proceeded silently after
   * timeout, which produced empty-grid extractions; callers must now decide.
   *
   * opts: { text='Fully Loaded', contains=false, loadedTimeoutMs=30000,
   *         loadedPollMs=500, root }
   * opts.root scopes the scan (e.g. pass the ROI combobox element and
   * contains:true to reproduce the combobox-status variant).
   */
  function waitFullyLoaded(opts) {
    var text = (opts && opts.text) || 'Fully Loaded';
    var contains = !!(opts && opts.contains);
    var timeoutMs = _opt(opts, 'loadedTimeoutMs');
    var pollMs = _opt(opts, 'loadedPollMs');
    var root = _scope(opts);
    var t0 = Date.now();

    return new Promise(function (resolve) {
      (function check() {
        var loaded = false;
        if (root !== document && root.nodeType === 1) {
          var t = _text(root);
          loaded = contains ? t.indexOf(text) >= 0 : t === text;
        }
        if (!loaded) {
          var els = (root.nodeType === 1 ? root : document).querySelectorAll('p, span, div');
          for (var i = 0; i < els.length; i++) {
            if (!_visible(els[i])) continue;
            var s = _text(els[i]);
            if (contains ? s.indexOf(text) >= 0 : s === text) { loaded = true; break; }
          }
        }
        if (loaded) {
          resolve({ loaded: true, elapsedMs: Date.now() - t0 });
        } else if (Date.now() - t0 > timeoutMs) {
          resolve({ loaded: false, elapsedMs: Date.now() - t0, timedOut: true });
        } else {
          setTimeout(check, pollMs);
        }
      })();
    });
  }

  /**
   * setReactInput(inputEl, value) → {value}
   *
   * Set a React CONTROLLED input's value so React actually sees it: use the
   * native HTMLInputElement value setter (bypassing React's descriptor), then
   * dispatch bubbling 'input' + 'change'. document.execCommand('insertText')
   * silently fails on these inputs.
   */
  function setReactInput(inputEl, value) {
    if (!inputEl || inputEl.tagName !== 'INPUT') {
      throw new Error('_cartoUi.setReactInput: expected an <input> element.');
    }
    var nativeSetter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype, 'value'
    ).set;
    nativeSetter.call(inputEl, value);
    inputEl.dispatchEvent(new Event('input', { bubbles: true }));
    inputEl.dispatchEvent(new Event('change', { bubbles: true }));
    return { value: inputEl.value };
  }

  window._cartoUi = {
    findTab: findTab,
    clickTab: clickTab,
    findButtonByLabel: findButtonByLabel,
    isInteractable: isInteractable,
    findComboboxes: findComboboxes,
    selectComboboxOption: selectComboboxOption,
    listComboboxOptions: listComboboxOptions,
    selectLayer: selectLayer,
    findLayerRow: findLayerRow,
    toggleLayerEye: toggleLayerEye,
    dismissBackdrop: dismissBackdrop,
    waitFullyLoaded: waitFullyLoaded,
    setReactInput: setReactInput
  };
})();
