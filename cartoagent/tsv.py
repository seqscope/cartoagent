"""TSV helpers. Always read by header name; punkst headers may start with '#'.

The code is `cartoagent_lite.tables`, in cartoagent-lite (the `lite/` folder of the checkout;
docs/adr/0022-cartoagent-lite-is-the-base.md): the functions here are lite's own objects, kept once.
"""
from cartoagent import lite as _lite

_t = _lite.load("tables", needs=("read_tsv", "write_tsv", "read_header"))

_open_text = _t._open_text
read_header = _t.read_header
read_tsv = _t.read_tsv
write_tsv = _t.write_tsv
