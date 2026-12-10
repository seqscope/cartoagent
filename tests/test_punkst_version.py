"""punkst v0.1.5 or newer: `tools.punkst_old` tells an older punkst by the table it writes for lite's three-molecule
file (punkst has no --version), and `doctor` and `draw overlay` use it."""
import os

from cartoagent import tools


def _punkst(folder, first_label):
    """A stand-in for punkst that writes the table of the three-molecule file with `first_label` in its label."""
    folder.mkdir()
    path = folder / "punkst"
    path.write_text('#!/bin/sh\ncase "$*" in *--help*) exit 0;; esac\nout=""\n'
                    'while [ $# -gt 0 ]; do if [ "$1" = "--out" ]; then out="$2"; fi; shift; done\n'
                    "printf '#x\\ty\\tgene\\tcount\\tprobe_K1\\tprobe_P1\\n1\\t1\\tA\\t1\\t" + first_label
                    + "\\t0.5\\n' > \"$out.tsv\"\n")
    os.chmod(path, 0o755)
    return str(path)


def test_an_older_punkst_is_told_by_its_empty_label(tmp_path):
    assert tools.punkst_old(_punkst(tmp_path / "old", "")) is True
    assert tools.punkst_old(_punkst(tmp_path / "new", "3")) is False
    assert tools.punkst_old(str(tmp_path / "no-such-punkst")) is False


def test_doctor_says_when_punkst_is_older(tmp_path, monkeypatch):
    from cartoagent import cli
    monkeypatch.setenv("CARTOAGENT_PUNKST", _punkst(tmp_path / "old", ""))
    code, payload = cli.invoke(["doctor", "--offline"])
    rep = payload.get("result", payload)
    assert rep["tools"]["punkst"]["older_than_0_1_5"] is True, (code, sorted(payload))
