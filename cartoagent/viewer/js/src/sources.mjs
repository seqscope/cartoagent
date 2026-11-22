// The two ways the map reads a PMTiles file. Every byte request of every layer passes through one of the two
// classes below, so there is one place that counts bytes and one place that can refuse a request that is too
// large.
//
//   HttpSource     a public https URL (CartoStore or another public bucket): the browser asks for byte ranges
//                  itself; the kernel is not involved.
//   KernelSource   a local file: the browser asks the kernel for a byte range over the widget's own message
//                  channel ({type: "range", id, key, offset, length}); the kernel answers
//                  {type: "range_reply", id, etag} with the bytes as a binary buffer, or with {error} (and
//                  the etag too, when the request started after the end of the file).
//                  `key` is a short id made in Python; no file path ever reaches the browser.
//                  No web server and no second port: the requests travel over the connection the widget
//                  already has, so a local file is shown wherever the notebook itself is shown. One request
//                  asks for at most KERNEL_MAX_BYTES (the kernel refuses more).
//                  A request waits until the kernel answers it: a kernel that is busy with a cell may answer
//                  only when the cell ends, and the tiles are then drawn late, not left out. A request ends
//                  without an answer only when the map moved on (the request was aborted), or when the
//                  kernel can no longer be reached (it was stopped or restarted, or the cell was run again
//                  and closed this map): then every waiting request ends with one plain line.
//                  Every request has an id of its own, "<a random part made once per drawing>:<count>". One
//                  widget shown twice (or on two pages) gives two drawings that both hear every answer of
//                  the widget, so a plain count would mix their answers up.
//                  When the file was replaced while the map is open (the etag of an answer is not the one
//                  the header was read with), the request ends with pmtiles' EtagMismatch, on which pmtiles
//                  reads the header and the directories again and asks once more.
//
// The pmtiles Protocol object finds an opened file by the name its source gives (getKey). There is one such
// object per widget object (the browser loads the bundle once for each), and one widget can be shown several
// times, each showing a map of its own with the same key ("k1") or the same URL. So every source is named
// "<map id>/<key or URL>", where the map id is made once per drawn map (index.js). The message sent to the
// kernel still carries the short key.
import { EtagMismatch, FetchSource, PMTiles } from "pmtiles";

export const KERNEL_MAX_BYTES = 32 * 1024 * 1024;   // the same limit as MAX_RANGE_BYTES in viewer/widget.py
const CLOSED = "this map is no longer connected to the kernel (the kernel was stopped or restarted, or the cell "
  + "was run again); run the cell again to get the map back";
const CHANGED = "the local file of this layer changed while it was being read; run the cell again";

export function newStats() {
  return { http_requests: 0, http_bytes: 0, channel_requests: 0, channel_bytes: 0 };
}

function tooLarge(length, limit) {
  return limit && length > limit
    ? new Error(`a request for ${length} bytes is over the limit of ${limit} bytes for this layer`)
    : null;
}

export class HttpSource {
  constructor(url, stats, maxRequestBytes = null, name = null) {
    this.inner = new FetchSource(url);
    this.stats = stats;
    this.limit = maxRequestBytes;
    this.name = name || url;
  }
  getKey() { return this.name; }
  async getBytes(offset, length, signal, etag) {
    const refused = tooLarge(length, this.limit);
    if (refused) throw refused;
    const reply = await this.inner.getBytes(offset, length, signal, etag);
    this.stats.http_requests += 1;
    this.stats.http_bytes += reply.data.byteLength;
    return reply;
  }
}

// One table of waiting requests per drawing (anywidget hands every drawing of a widget its own `model` object).
// Answers are matched by id; an answer to a request of another drawing of the same widget has an id that is
// not in this table and is left alone.
function randomPart() {
  const a = new Uint32Array(2);
  if (globalThis.crypto && globalThis.crypto.getRandomValues) globalThis.crypto.getRandomValues(a);
  else { a[0] = Math.random() * 2 ** 32; a[1] = Math.random() * 2 ** 32; }
  return a[0].toString(36) + a[1].toString(36);
}
const channels = new WeakMap();
function channelOf(model) {
  let ch = channels.get(model);
  if (ch) return ch;
  ch = { token: randomPart(), next: 0, waiting: new Map(), closed: false };
  channels.set(model, ch);
  model.on("msg:custom", (msg, buffers) => {
    if (!msg || msg.type !== "range_reply") return;
    const w = ch.waiting.get(msg.id);
    if (!w) return;                       // asked by another drawing or page, or no longer wanted
    ch.waiting.delete(msg.id);
    // the file is not the one the header was read with (also when a shorter file made the request run past its end)
    if (w.etag && msg.etag && msg.etag !== w.etag) { w.reject(new EtagMismatch(CHANGED)); return; }
    if (msg.error) { w.reject(new Error(msg.error)); return; }
    const b = buffers && buffers[0];
    if (!b) { w.reject(new Error("the kernel answered without data")); return; }
    const data = b instanceof ArrayBuffer ? b : b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
    w.stats.channel_requests += 1;
    w.stats.channel_bytes += data.byteLength;
    w.resolve({ data, etag: msg.etag });
  });
  // nothing will answer any more: end every waiting request with the one line
  ch.drop = () => {
    const waiting = [...ch.waiting.values()];
    ch.waiting.clear();
    for (const w of waiting) w.reject(new Error(CLOSED));
  };
  const closed = () => { ch.closed = true; ch.drop(); };     // the widget was closed
  model.on("comm:close", closed);
  model.on("destroy", closed);
  return ch;
}

export class KernelSource {
  constructor(key, model, stats, maxRequestBytes = null, name = null) {
    this.key = key;
    this.model = model;
    this.stats = stats;
    this.limit = maxRequestBytes || KERNEL_MAX_BYTES;
    this.name = name || key;
    this.channel = channelOf(model);
  }
  getKey() { return this.name; }
  // `etag` is the etag the header of the file was read with (pmtiles passes it with every later request).
  getBytes(offset, length, signal, etag) {
    const refused = tooLarge(length, this.limit);
    if (refused) return Promise.reject(refused);
    if (signal && signal.aborted) return Promise.reject(new DOMException("aborted", "AbortError"));
    const ch = this.channel;
    if (ch.closed) return Promise.reject(new Error(CLOSED));
    return new Promise((resolve, reject) => {
      const id = `${ch.token}:${++ch.next}`;
      const giveUp = (error) => { if (ch.waiting.delete(id)) reject(error); };
      ch.waiting.set(id, { resolve, reject, stats: this.stats, etag });
      if (signal) signal.addEventListener("abort", () => giveUp(new DOMException("aborted", "AbortError")), { once: true });
      try {
        this.model.send({ type: "range", id, key: this.key, offset, length });
      } catch (e) {                       // JupyterLab refuses to send once the kernel is gone
        ch.drop();
      }
    });
  }
}

// Opens the PMTiles file of one layer of the map message. `source` is {url: "https://..."} or {key: "k3"}.
// `mapId` is the id of the drawn map ("m3"). Returns the name MapLibre uses for the file ("pmtiles://" + key,
// with key = "<mapId>/<key or URL>") and the opened file.
export function openSource(source, model, stats, maxRequestBytes = null, mapId = "m0") {
  if (source && source.key) {
    const name = `${mapId}/${source.key}`;
    return { key: name, pm: new PMTiles(new KernelSource(source.key, model, stats, maxRequestBytes, name)) };
  }
  if (source && source.url) {
    const name = `${mapId}/${source.url}`;
    return { key: name, pm: new PMTiles(new HttpSource(source.url, stats, maxRequestBytes, name)) };
  }
  throw new Error("this layer has no data source");
}

// The pixel size of a raster tile, read from one decoded tile (512 for most rasters, 256 for some: it is read,
// never assumed). Tries the tile over the middle of the file's bounds at its lowest zoom, then every tile of
// that zoom inside the bounds. 0 when no tile could be read.
export async function rasterTilePx(pm, header) {
  const widthOf = async (z, x, y) => {
    const t = await pm.getZxy(z, x, y);
    if (!t || !t.data || !t.data.byteLength) return 0;
    const bmp = await createImageBitmap(new Blob([t.data]));
    const w = bmp.width;
    if (bmp.close) bmp.close();
    return w;
  };
  const tileOf = (lon, lat, z) => {
    const n = 2 ** z;
    const s = Math.sin((lat * Math.PI) / 180);
    const clamp = (v) => Math.min(n - 1, Math.max(0, v));
    return [clamp(Math.floor(((lon + 180) / 360) * n)), clamp(Math.floor((0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n))];
  };
  const z = header.minZoom;
  const [cx, cy] = tileOf((header.minLon + header.maxLon) / 2, (header.minLat + header.maxLat) / 2, z);
  let w = await widthOf(z, cx, cy);
  if (w) return w;
  const [x0, y1] = tileOf(header.minLon, header.minLat, z);
  const [x1, y0] = tileOf(header.maxLon, header.maxLat, z);
  for (let x = x0; x <= x1; x++) {
    for (let y = y0; y <= y1; y++) {
      w = await widthOf(z, x, y);
      if (w) return w;
    }
  }
  return 0;
}
