// Test harness for the CartoScope browser modules in cartoagent/js/cartoscope/.
//
// loadModules(['fiber', 'roi_io'], { ...globals }) runs each module file in one
// vm context whose global object IS `window`, with a small fake document and the
// browser globals the modules touch. Extra globals (stubs of other modules,
// window._cartoCatalog, fetch, ...) are passed in and can be changed later on the
// returned window object. No browser and no network are involved.
//
// Values created inside the context come from another realm, so compare them
// with plain() (a JSON round trip) and check rejections with rejectsWith().

import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const MODULE_DIR = new URL('../../cartoagent/js/cartoscope/', import.meta.url);

// A minimal element: enough for the modules' own DOM calls in these tests.
export function fakeElement(tag = 'div', props = {}) {
  const el = {
    nodeType: 1,
    tagName: String(tag).toUpperCase(),
    children: [],
    childNodes: [],
    parentElement: null,
    textContent: '',
    style: {},
    attributes: {},
    events: [],
    clicks: 0,
    offsetParent: {},
    getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; },
    setAttribute(name, value) { this.attributes[name] = String(value); },
    appendChild(child) { child.parentElement = this; this.children.push(child); return child; },
    removeChild(child) {
      this.children = this.children.filter((c) => c !== child);
      child.parentElement = null;
      return child;
    },
    contains(other) {
      for (let n = other; n; n = n.parentElement) if (n === this) return true;
      return false;
    },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    closest() { return null; },
    dispatchEvent(ev) { this.events.push(ev); return true; },
    click() { this.clicks++; if (this.onclick) this.onclick(); },
    getBoundingClientRect() { return { left: 0, top: 0, width: 10, height: 10 }; },
  };
  return Object.assign(el, props);
}

// document.querySelector / querySelectorAll answer from a selector → element(s)
// map; getElementById from an id → element map.
export function fakeDocument({ selectors = {}, ids = {} } = {}) {
  const body = fakeElement('body');
  const doc = {
    body,
    selectors,
    created: [],
    querySelector(sel) {
      const v = this.selectors[sel];
      return Array.isArray(v) ? (v[0] || null) : (v || null);
    },
    querySelectorAll(sel) {
      const v = this.selectors[sel];
      return Array.isArray(v) ? v : (v ? [v] : []);
    },
    getElementById(id) { return ids[id] || null; },
    createElement(tag) {
      const el = fakeElement(tag);
      this.created.push(el);
      return el;
    },
    dispatchEvent() { return true; },
    elementFromPoint() { return null; },
  };
  return doc;
}

class FakeEvent {
  constructor(type, init = {}) { this.type = type; Object.assign(this, init); }
}

class FakeDataTransfer {
  constructor() {
    const files = [];
    this.files = files;
    this.items = { add(f) { files.push(f); } };
  }
}

class FakeFile {
  constructor(parts, name, opts = {}) {
    this.parts = parts;
    this.name = name;
    this.type = opts.type || '';
  }
}

// URL with a recording createObjectURL/revokeObjectURL (the real ones need a
// Blob registry that tests do not need).
function fakeUrlClass(log) {
  class U extends URL {}
  U.createObjectURL = (blob) => { log.push(blob); return 'blob:fake/' + log.length; };
  U.revokeObjectURL = () => {};
  return U;
}

export function loadModules(names, globals = {}) {
  const objectUrls = [];
  const sandbox = {
    console,
    setTimeout,
    clearTimeout,
    Blob,
    File: FakeFile,
    DataTransfer: FakeDataTransfer,
    Event: FakeEvent,
    MouseEvent: FakeEvent,
    KeyboardEvent: FakeEvent,
    TextDecoder,
    TextEncoder,
    URL: fakeUrlClass(objectUrls),
    crypto: globalThis.crypto,
    innerWidth: 1280,
    innerHeight: 800,
    document: fakeDocument(),
    objectUrls,
    ...globals,
  };
  sandbox.window = sandbox;
  const ctx = vm.createContext(sandbox);
  for (const name of names) {
    const url = new URL(name + '.js', MODULE_DIR);
    vm.runInContext(readFileSync(url, 'utf8'), ctx, { filename: url.pathname });
  }
  return ctx;
}

// JSON round trip: turns context-realm objects into plain host objects.
export function plain(x) {
  return x === undefined ? undefined : JSON.parse(JSON.stringify(x));
}

// Assert that `promiseOrFn` rejects (or throws) with a message matching `re`.
export async function rejectsWith(promiseOrFn, re) {
  let err = null;
  try {
    await (typeof promiseOrFn === 'function' ? promiseOrFn() : promiseOrFn);
  } catch (e) {
    err = e;
  }
  assert.ok(err, 'expected a rejection matching ' + re);
  assert.match(String(err && err.message), re);
  return err;
}

// Assert that a synchronous call throws with a message matching `re`.
export function throwsWith(fn, re) {
  let err = null;
  try { fn(); } catch (e) { err = e; }
  assert.ok(err, 'expected a throw matching ' + re);
  assert.match(String(err && err.message), re);
  return err;
}

// A fake fetch over a {url: body} table. Bodies may be objects (JSON) or strings.
export function fakeFetch(table, log = []) {
  return function fetch(url) {
    log.push(String(url));
    if (!(url in table)) {
      return Promise.resolve({ ok: false, status: 404 });
    }
    const body = table[url];
    const text = typeof body === 'string' ? body : JSON.stringify(body);
    const bytes = new TextEncoder().encode(text);
    return Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve(JSON.parse(text)),
      text: () => Promise.resolve(text),
      arrayBuffer: () => Promise.resolve(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)),
    });
  };
}
