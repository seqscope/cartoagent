"""Color tables per layer: read Catalog colour tables, generate palettes, write punkst --in-color.

A color table is a DataFrame with columns `K name hex r g b` (r, g, b are ints 0-255),
one row per label K, sorted by K.

Sources: cartloader `<m>-rgb.tsv` (`Name Color_index R G B`, 0-1 floats) referenced by a Catalog, a
`R G B Color_hex Name` table (0-255; the punkst --in-color layout written here), or `palette(n)` for
layers without a table (e.g. TopACT).
"""

import colorsys
import logging
from pathlib import Path

import pandas as pd

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

COLUMNS = ["K", "name", "hex", "r", "g", "b"]
MISSING_HEX = "#808080"

# Okabe-Ito without black (colorblind-safe); used when n <= 7.
OKABE_ITO = ["#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7"]
# matplotlib tab20, saturated members first, then the light partners; used when n <= 20.
TAB20 = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2",
         "#7f7f7f", "#bcbd22", "#17becf",
         "#aec7e8", "#ffbb78", "#98df8a", "#ff9896", "#c5b0d5", "#c49c94", "#f7b6d2",
         "#c7c7c7", "#dbdb8d", "#9edae5"]


def _read_tsv(path):
    from cartoagent.tsv import read_tsv   # lazy: the data layer is a separate module
    return read_tsv(path)


def hex_to_rgb(h):
    """'#ff6565' or 'ff6565' (or '#f66') -> (255, 101, 101)."""
    s = str(h).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise UserFixableError(f"not a hex color: {h!r}")
    try:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        raise UserFixableError(f"not a hex color: {h!r}") from None


def rgb_to_hex(r, g=None, b=None):
    """(r, g, b) ints 0-255 (or a 3-tuple) -> '#rrggbb'."""
    if g is None:
        r, g, b = r
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(round(v)))) for v in (r, g, b)))


def rgb01_to_255(v):
    return int(round(float(v) * 255))


def _extend(n):
    """n deterministic, well-separated colors beyond tab20 (golden-angle hue, alternating L/S)."""
    out = []
    for i in range(n):
        h = (0.07 + i * 0.618033988749895) % 1.0
        light = (0.45, 0.65, 0.35)[i % 3]
        sat = (0.85, 0.60, 0.75)[(i // 3) % 3]
        out.append(rgb_to_hex(*(c * 255 for c in colorsys.hls_to_rgb(h, light, sat))))
    return out


def palette(n):
    """n distinct hex colors, deterministic. Okabe-Ito (n<=7), tab20 (n<=20), then extended."""
    if n <= len(OKABE_ITO):
        return OKABE_ITO[:n]
    if n <= len(TAB20):
        return TAB20[:n]
    return TAB20 + _extend(n - len(TAB20))


def make_table(ks, hexes, names=None):
    """Build a color table from parallel lists of K and hex (and optional names)."""
    ks = [int(k) for k in ks]
    rgb = [hex_to_rgb(h) for h in hexes]
    names = [str(k) for k in ks] if names is None else [str(n) for n in names]
    df = pd.DataFrame({"K": ks, "name": names, "hex": [rgb_to_hex(c) for c in rgb],
                       "r": [c[0] for c in rgb], "g": [c[1] for c in rgb], "b": [c[2] for c in rgb]})
    return df.sort_values("K").reset_index(drop=True)[COLUMNS]


def generated_table(n, names=None):
    """Color table for labels 0..n-1 from `palette(n)`."""
    return make_table(range(n), palette(n), names)


def read_color_table(path):
    """Read a cartloader `-rgb.tsv` (0-1), an `R G B Color_hex Name` table (0-255) or any table with
    R G B (or Color_hex/hex) columns. K comes from `Name` (if integer), else `Color_index`,
    else the row order. Returns `K name hex r g b` with name = str(K)."""
    df = _read_tsv(path)
    cols = {c.lower(): c for c in df.columns}
    if all(c in cols for c in ("r", "g", "b")):
        rgb = df[[cols["r"], cols["g"], cols["b"]]].astype(float)
        if rgb.to_numpy().max() <= 1.0:  # cartloader 0-1 floats
            rgb = rgb * 255
        hexes = [rgb_to_hex(*row) for row in rgb.itertuples(index=False)]
    elif "color_hex" in cols or "hex" in cols:
        hexes = [rgb_to_hex(hex_to_rgb(h)) for h in df[cols.get("color_hex", cols.get("hex"))]]
    else:
        raise UserFixableError(f"{path}: no R G B or Color_hex columns ({list(df.columns)})")
    ks = None
    for key in ("name", "color_index", "k"):
        if key in cols:
            vals = pd.to_numeric(df[cols[key]], errors="coerce")
            if vals.notna().all():
                ks = vals.astype(int).tolist()
                break
    if ks is None:
        ks = list(range(len(df)))
    return make_table(ks, hexes)


def fill_missing(df, n):
    """Ensure rows for K = 0..n-1 exist; add palette colors for missing ones (logged)."""
    have = set(df["K"])
    missing = [k for k in range(n) if k not in have]
    if not missing:
        return df
    log.warning("color table lacks %d of %d labels; using generated colors for them", len(missing), n)
    pal = palette(n)
    extra = make_table(missing, [pal[k] for k in missing])
    return pd.concat([df, extra]).sort_values("K").reset_index(drop=True)


def write_punkst_color_table(df, path):
    """Write a color table for punkst `--in-color` (draw-pixel-factors, draw-lowres-factors).

    punkst skips lines starting with '#' or 'R', reads the first three integer columns as
    R G B (0-255), and assigns valid lines to factors 0, 1, ... in file order. So rows are
    written for K = 0..max(K) in order; gaps are filled with grey.
    """
    df = df[df["K"] >= 0].sort_values("K")
    by_k = {int(r.K): r for r in df.itertuples(index=False)}
    n = (max(by_k) + 1) if by_k else 0
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    gaps = 0
    with open(path, "w") as fh:
        fh.write("R\tG\tB\tColor_hex\tName\n")
        for k in range(n):
            row = by_k.get(k)
            if row is None:
                gaps += 1
                r, g, b = hex_to_rgb(MISSING_HEX)
            else:
                r, g, b = int(row.r), int(row.g), int(row.b)
            fh.write(f"{r}\t{g}\t{b}\t{rgb_to_hex(r, g, b)}\t{k}\n")
    if gaps:
        log.warning("%s: %d label(s) without a color written as grey", path, gaps)
    return path


def read_layer_colors(path, layer=None):
    """Color table from a TSV: a `K [name] hex|color` table (`cartoagent colors match`, a draw legend.tsv;
    rows of other layers are dropped when it has a `layer` column), else any format
    `read_color_table` understands (cartloader -rgb.tsv, `R G B Color_hex Name`)."""
    p = Path(path)
    if not p.exists():
        raise UserFixableError(f"color table not found: {path}")
    df = _read_tsv(p)
    hexcol = "hex" if "hex" in df.columns else "color" if "color" in df.columns else None
    if "K" in df.columns and hexcol:
        if layer is not None and "layer" in df.columns:
            if layer not in set(df["layer"].astype(str)):
                raise UserFixableError(f"{path}: no rows for layer '{layer}' (have {sorted(set(df['layer']))})")
            df = df[df["layer"].astype(str) == layer]
        df = df.drop_duplicates("K")
        names = df["name"].astype(str) if "name" in df.columns else None
        return make_table(df["K"], df[hexcol], names)
    return read_color_table(p)


def override(base, table):
    """`base` colour table with the hex of every K in `table` replaced (names of `base` kept; K only
    in `table` are added). Returns (table, [K of base not covered by `table`])."""
    new = dict(zip(table["K"].astype(int), table["hex"]))
    out = base.copy()
    out["hex"] = [new.get(int(k), h) for k, h in zip(out["K"], out["hex"])]
    extra = [k for k in new if k not in set(out["K"].astype(int))]
    if extra:
        out = pd.concat([out, make_table(extra, [new[k] for k in extra])])
    rgb = [hex_to_rgb(h) for h in out["hex"]]
    out["r"], out["g"], out["b"] = [c[0] for c in rgb], [c[1] for c in rgb], [c[2] for c in rgb]
    uncovered = sorted(set(out["K"].astype(int)) - set(new))
    return out.sort_values("K").reset_index(drop=True)[COLUMNS], uncovered


def split_colors(values):
    """`--colors` values -> (hex list string or None, {layer: colour table}). An item `LAYER:TSV` is a per-layer
    colour table (K name hex: a `colors match` or `colors export` table, a draw legend.tsv, a cartloader -rgb.tsv);
    repeating a layer merges its tables in order (later rows win per K). Anything else is one comma list of hex
    colours (for highlighted channels or genes)."""
    hexes, tables = None, {}
    for v in ([values] if isinstance(values, str) else list(values or [])):
        layer, sep, path = str(v).partition(":")
        if sep and not layer.startswith("#") and path:
            lay, t = layer.strip(), read_layer_colors(path.strip(), layer=layer.strip())
            if lay in tables:      # repeated for one layer: later tables override earlier ones per K
                src = f"{tables[lay].attrs['source']} + {path.strip()}"
                t, _ = override(tables[lay], t)
            else:
                src = path.strip()
            tables[lay] = t
            tables[lay].attrs["source"] = src
        else:
            if hexes is not None:
                raise UserFixableError("give one comma list of hex colours in --colors (plus any LAYER:TSV)")
            hexes = v
    return hexes, tables


def layer_override(tables, *ids):
    """The `split_colors` table given for any of `ids` (layer id spellings: t12-f48 = t12_f48), or None."""
    from cartoagent.dataset import canonical_layer_id   # lazy: colors stays below the data layer
    want = {canonical_layer_id(i) for i in ids if i}
    for k, t in tables.items():
        if k in ids or canonical_layer_id(k) in want:
            return t
    return None


def shade(hex_color, i, avoid=(), min_distance=40.0):
    """A variant of a colour for the i-th (i >= 1) extra label sharing it: lightness offsets
    +0.15, -0.15, +0.30, -0.30, ... (HLS, clamped to [0.12, 0.90]), starting at the i-th offset and
    skipping candidates within `min_distance` (RGB) of the base or of any colour in `avoid`."""
    r, g, b = (c / 255 for c in hex_to_rgb(hex_color))
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    offs = [sgn * 0.15 * n for n in range(1, 7) for sgn in (1, -1)]
    offs = offs[(i - 1) % len(offs):] + offs[:(i - 1) % len(offs)]
    taken = [hex_color] + list(avoid)
    cands = []
    for o in offs:
        c = rgb_to_hex(*(v * 255 for v in colorsys.hls_to_rgb(h, min(0.90, max(0.12, light + o)), s)))
        cands.append(c)
        if all(distance(c, t) >= min_distance for t in taken):
            return c
    return max(cands, key=lambda c: min(distance(c, t) for t in taken))


def distance(h1, h2):
    """Euclidean RGB distance (0-441) between two hex colours."""
    a, b = hex_to_rgb(h1), hex_to_rgb(h2)
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5
