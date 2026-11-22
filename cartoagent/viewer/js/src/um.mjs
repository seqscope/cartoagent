// µm arithmetic of the interactive map (ADR 0016). Pure functions: no DOM, no MapLibre, no network, so node can
// test them (tests/js/viewer_um.test.mjs).
//
// Catalog µm are Web-Mercator metres (EPSG:3857), the same numbers as cartoagent/raster.py (R, lonlat_to_um,
// um_per_px) and cartoagent/viewer/coords.py. A length "in Catalog µm" is a coordinate length; a length "in tissue
// µm" is that divided by the Dataset's Expansion factor (1 for most assays).

export const R = 20037508.342789244;      // half the width of the Web-Mercator world, as in raster.R
export const MAP_TILE_PX = 512;           // MapLibre's own tile size: zoom 0 shows the world in 512 screen pixels
export const MAX_ZOOM = 24;

// ---- positions ------------------------------------------------------------------------------------

// Catalog µm -> [lon, lat] in degrees.
export function umToLonLat(x, y) {
  return [(x / R) * 180, (Math.atan(Math.sinh((y * Math.PI) / R)) * 180) / Math.PI];
}

// [lon, lat] in degrees -> Catalog µm (raster.lonlat_to_um).
export function lonLatToUm(lon, lat) {
  return [(lon * R) / 180, (Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * R) / Math.PI];
}

// ---- zoom -----------------------------------------------------------------------------------------

// Catalog µm covered by one screen pixel at a MapLibre zoom (raster.um_per_px(zoom, 512), for any zoom).
export function umPerPx(zoom) {
  return (2 * R) / MAP_TILE_PX / 2 ** zoom;
}

// The MapLibre zoom at which one screen pixel covers `um` Catalog µm.
export function zoomForUmPerPx(um) {
  if (!(um > 0)) throw new Error('µm per pixel must be above 0, got ' + um);
  return Math.log2((2 * R) / MAP_TILE_PX / um);
}

// ---- the mirror -----------------------------------------------------------------------------------

// The default orientation is shown by flipping the map top to bottom (message field `mirror`). A point given in
// screen pixels, as the user sees it, has this y inside MapLibre's own unflipped picture, and the other way round.
export function mirrorY(y, boxHeight, mirror) {
  return mirror ? boxHeight - y : y;
}

// ---- the first view -------------------------------------------------------------------------------

// Centre, zoom and bearing that show the message's frame in a box of boxWidth x boxHeight screen pixels.
// The first view is set with these three numbers, not with fitBounds.
// The scale is the static image's own µm per pixel, used unchanged, when it is known: the argument
// `staticUmPerPx`, else the message field `um_per_px` (the rule of cartoagent/viewer/coords.py camera()).
// Only without it is the scale fitted: the frame is turned by the bearing and the upright box around the
// turned frame is fitted into the box, which at a free angle differs a little from the static image's scale.
export function camera(msg, boxWidth, boxHeight, staticUmPerPx) {
  const corners = (msg.frame_lonlat || []).map(([lon, lat]) => lonLatToUm(lon, lat));
  if (corners.length !== 4) throw new Error('the map message needs four frame corners, got ' + corners.length);
  if (!(boxWidth > 0 && boxHeight > 0)) throw new Error('the map box needs a width and a height above 0');
  const cx = corners.reduce((s, c) => s + c[0], 0) / 4;
  const cy = corners.reduce((s, c) => s + c[1], 0) / 4;
  const bearing = Number(msg.bearing) || 0;
  const a = (bearing * Math.PI) / 180;
  const cos = Math.cos(a);
  const sin = Math.sin(a);
  const turned = corners.map(([x, y]) => [(x - cx) * cos - (y - cy) * sin, (x - cx) * sin + (y - cy) * cos]);
  const span = (i) => Math.max(...turned.map((c) => c[i])) - Math.min(...turned.map((c) => c[i]));
  if (!(span(0) > 0 && span(1) > 0)) throw new Error('the frame of the map message has no area');
  const given = staticUmPerPx != null ? staticUmPerPx : msg.um_per_px;
  if (given != null && !(Number(given) > 0)) throw new Error('µm per pixel must be above 0, got ' + given);
  const um = given != null ? Number(given) : Math.max(span(0) / boxWidth, span(1) / boxHeight);
  return { center: umToLonLat(cx, cy), centerUm: [cx, cy], zoom: zoomForUmPerPx(um), bearing, umPerPx: um };
}

// ---- line width -----------------------------------------------------------------------------------

// Screen pixels of a line that is `widthUm` Catalog µm wide at a zoom (never thinner than minPx).
export function lineWidthPx(widthUm, zoom, minPx = 1) {
  return Math.max(minPx, widthUm / umPerPx(zoom));
}

// The same as a MapLibre expression of the zoom: exactly widthUm / umPerPx(zoom), held at minPx where that would
// be thinner. Base-2 interpolation between two stops doubles the width per zoom level, so it is exact, not an
// approximation. Without a width in µm the line is minPx wide at every zoom.
export function lineWidthExpression(widthUm, minPx = 1) {
  if (!(widthUm > 0)) return minPx;
  const top = widthUm / umPerPx(MAX_ZOOM);
  if (top <= minPx) return minPx;
  const zMin = MAX_ZOOM - Math.log2(top / minPx);          // the zoom at which the line is exactly minPx wide
  if (zMin <= 0) return ['interpolate', ['exponential', 2], ['zoom'], 0, widthUm / umPerPx(0), MAX_ZOOM, top];
  return ['interpolate', ['exponential', 2], ['zoom'], 0, minPx, zMin, minPx, MAX_ZOOM, top];
}

// ---- scale bar ------------------------------------------------------------------------------------

function plainNumber(v) {
  return String(Number(v.toPrecision(12)));
}

// The words the static image uses for an Expansion factor other than 1 ('' otherwise).
export function expansionNote(expansion) {
  const e = Number(expansion) || 1;
  return e !== 1 ? 'expansion-corrected (' + plainNumber(e) + 'x)' : '';
}

// A scale bar for the current zoom: the length among 1, 2, 5 x 10^n tissue µm whose bar is nearest to targetPx
// screen pixels. catalogUmPerPx is umPerPx(zoom); the bar spans um x Expansion factor Catalog µm, as in the
// static image. Returns { um, px, label }.
export function scaleBar(catalogUmPerPx, expansion = 1, targetPx = 100) {
  const e = Number(expansion) || 1;
  const tissuePerPx = catalogUmPerPx / e;
  if (!(tissuePerPx > 0) || !Number.isFinite(tissuePerPx)) throw new Error('µm per pixel must be above 0');
  const want = tissuePerPx * targetPx;
  const n = Math.floor(Math.log10(want));
  let best = null;
  for (let k = n - 1; k <= n + 1; k++) {
    for (const m of [1, 2, 5]) {
      const um = k >= 0 ? m * 10 ** k : m / 10 ** -k;
      const off = Math.abs(Math.log(um / want));
      if (!best || off < best.off) best = { um, off };
    }
  }
  const note = expansionNote(e);
  return {
    um: best.um,
    px: best.um / tissuePerPx,
    label: plainNumber(best.um) + ' µm' + (note ? ', ' + note : ''),
  };
}

// ---- the printed view -----------------------------------------------------------------------------

// The upright box around points in Catalog µm: [xmin, ymin, xmax, ymax].
export function boxAround(pointsUm) {
  if (!pointsUm || !pointsUm.length) throw new Error('no points to put a box around');
  const xs = pointsUm.map((p) => p[0]);
  const ys = pointsUm.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

function fixed(v, digits) {
  const s = v.toFixed(digits);
  return Number(s) === 0 ? (0).toFixed(digits) : s;       // never "-0.0"
}

// The line under the map. cornersUm: the four corners of what is visible, in Catalog µm (any order);
// centreUm: the middle of the view; catalogUmPerPx: umPerPx(zoom). The --bbox part can be pasted into a
// `cartoagent draw` command.
export function viewText(cornersUm, centreUm, catalogUmPerPx) {
  const b = boxAround(cornersUm).map((v) => fixed(v, 1));
  return '--bbox ' + b.join(' ') + '   centre ' + fixed(centreUm[0], 1) + ' ' + fixed(centreUm[1], 1) +
    '   ' + fixed(catalogUmPerPx, 4) + ' µm per pixel';
}
