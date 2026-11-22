"""A Runbook of the earlier layout for tests: `runbook new` makes the notebook layout, so a test of the earlier
layout (run.sh and a top-level results/) turns a fresh Runbook into one with `make`."""

from pathlib import Path

RUN_SH = "#!/usr/bin/env bash\nset -euo pipefail\n# cartoagent ... -o results/...\n"


def make(folder):
    """Turn a fresh Runbook folder into the earlier layout: no common/ and no items/, and a run.sh. Returns it."""
    folder = Path(folder)
    for name in ("common", "items"):
        d = folder / name
        if d.is_dir():
            for p in d.iterdir():
                assert p.name == ".gitkeep", f"{d} is not empty: {p.name}"
                p.unlink()
            d.rmdir()
    script = folder / "run.sh"
    script.write_text(RUN_SH, encoding="utf-8")
    script.chmod(0o755)
    return folder
