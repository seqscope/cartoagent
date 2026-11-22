"""`cartoagent report`: a local, self-contained interactive HTML Summary of an analysis's current findings.

API:
    spec, numbers, problems = check(spec_path, base=None)
    result = build(spec_path, out_html, base=None, history_dir=None, history=True, ...)

A Runbook whose words are in `summary/claims.yaml` (`shapes.route(root) == "report"`) gets its page from a
Clean run of its Report notebook instead; the modules are imported by name, the renderer is the same:

    from cartoagent.report import collect, export
    spec, numbers, problems = collect.to_spec(root)     # from the collected file and claims.yaml
    result = export.run(root)                           # the Report, or a Draft report; export.lines(result)

`build` draws the page of a `report.yaml` and never passes the Draft information to the renderer; only
`export.run` does.

The HTML is a LOCAL file. Nothing here uploads or publishes.
"""

import datetime as _dt
import logging
from pathlib import Path

from cartoagent.errors import UserFixableError
from cartoagent.report import history as H
from cartoagent.report.render import now_iso, render
from cartoagent.report.spec import Problems, TableCache, check, check_spec, files_read, load_spec

log = logging.getLogger("cartoagent")

WARN_MB = 25.0

__all__ = ["check", "build", "load_spec", "files_read","default_history_dir", "WARN_MB"]


def default_history_dir(out_html):
    """<runbook>/summary/report.html -> <runbook>/summary/report/history/ (next to the HTML)."""
    return Path(out_html).parent / "report" / "history"


def build(spec_path, out_html, base=None, history_dir=None, history=True, max_px=2000,
          max_image_mb=2.5, warn_mb=WARN_MB, cdn=True, keep_going=False, build_cmd=None,
          version=None, git_commit=None):
    """Check the spec, render the HTML, write it and the round snapshot. Returns a dict with
    out, size_mb, round, history files, warnings (check + build), errors (when keep_going)."""
    pr = Problems()
    spec = load_spec(spec_path, base=base, problems=pr)
    tables = TableCache()
    numbers = check_spec(spec, pr, tables)
    if pr.errors and not keep_going:
        raise UserFixableError(f"{len(pr.errors)} problem(s) in {spec_path}:\n  - " + "\n  - ".join(pr.errors)
                               + "\n(fix them, or pass --keep-going to render placeholders)")
    out = Path(out_html)
    hdir = Path(history_dir) if history_dir else default_history_dir(out)
    past = H.load_snapshots(hdir) if history else []
    date = spec.date or _dt.date.today().isoformat()
    snap = H.snapshot(spec, numbers, 0, date)
    rnd = H.choose_round(spec.round, snap, past)
    snap["round"] = rnd
    prev = H.previous(past, rnd)
    diff = H.diff(prev, snap) if history else None
    shown_hist = [s for s in past if s.get("round") != rnd] + [snap] if history else []
    shown_hist.sort(key=lambda s: s.get("round", 0))
    build_warnings = []
    info = {"out": out, "tables": tables, "warnings": build_warnings, "diff": diff, "history": shown_hist,
            "history_enabled": history, "history_dir": hdir if history else None, "round": rnd, "date": date,
            "built": now_iso(), "max_px": int(max_px), "max_image_bytes": int(max_image_mb * 1e6), "cdn": cdn,
            "build_cmd": build_cmd, "version": version, "git_commit": git_commit,
            "check_warnings": list(pr.warnings) + [f"ERROR: {e}" for e in pr.errors]}
    # two passes: the first measures embedded images for the provenance line
    page, img_bytes = render(spec, numbers, dict(info, log=False))
    n_images = page.count('id="img-')
    info.update(n_images=n_images, img_mb=img_bytes / 1e6)
    build_warnings.clear()
    page, img_bytes = render(spec, numbers, info)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    size_mb = out.stat().st_size / 1e6
    if size_mb > warn_mb:
        build_warnings.append(f"{out} is {size_mb:.1f} MB (> {warn_mb:g} MB): too big to e-mail; lower --max-px "
                              "or --max-image-mb, or drop large items")
    hist_files = H.save(hdir, snap, spec.path) if history else []
    return {"out": out, "size_mb": size_mb, "round": rnd, "previous_round": prev.get("round") if prev else None,
            "history_files": hist_files, "warnings": list(pr.warnings) + build_warnings, "errors": list(pr.errors),
            "n_claims": len(spec.claims), "n_items": len(spec.items), "n_images": n_images,
            "diff_changes": diff["n_changes"] if diff else None, "files_read": files_read(spec, build=True)}
