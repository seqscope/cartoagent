"""TSV helpers. Always read by header name; punkst headers may start with '#'."""

import gzip
import io
from pathlib import Path

import pandas as pd


def _open_text(path):
    path = str(path)
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"))
    return open(path)


def read_header(path):
    with _open_text(path) as fh:
        line = fh.readline().rstrip("\n")
    cols = line.split("\t")
    if cols and cols[0].startswith("#"):
        cols[0] = cols[0][1:]
    return cols


def read_tsv(path, **kwargs):
    """Read a TSV whose first line is a header, stripping a leading '#' from it."""
    cols = read_header(path)
    kwargs.setdefault("sep", "\t")
    kwargs.setdefault("na_values", ["NA", "nan", ""])
    kwargs.setdefault("low_memory", False)
    return pd.read_csv(path, skiprows=1, header=None, names=cols, **kwargs)


def write_tsv(df, path, index=False, float_format="%.6g"):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, sep="\t", index=index, float_format=float_format)
    return path
