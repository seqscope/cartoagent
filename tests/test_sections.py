"""Tests for cartoagent.sections, offline and synthetic. cartoagent.sections wraps lite's functions
(test_sections_shared pins that), and lite/tests/test_sections.py tests the algorithm; the tests here cover the file
functions cartoagent calls (detect, pin, read_points, write_points), the count floor read off the slide, the lattice
ids and the refusals of missing values.

The values below are TEST CONSTANTS copied from the profiles (data/profiles/mosta_stereoseq/sections.json and
pup_xenium5k/sections.json declare the same values; the expected results were written against them). They are never
package defaults: cartoagent.sections has none (docs/adr/0006-parameter-files.md).
"""
import numpy as np
import pytest

from cartoagent import sections as sc
from cartoagent.errors import UserFixableError

DETECT = dict(min_count=5, open_px=3, close_px=5, fill_holes=True, erode_px=0, min_area_um2=30000.0, row_gap_um=400.0,
              extent_thresh=0.25, core_ratio=0.25, merge_gap_um=-1.0, merge_min_jump=1.5, merge_diameter_um=1200.0,
              merge_touch_um=50.0, merge_size_frac=0.0, merge_max_area_mult=1.4, merge_frag_reach_um=0.0,
              merge_absorb_frac=0.0)
VALLEY = dict(bins=200, sigma=2.0, min_peak=0.05, depth=0.5)
HEX = dict(gap_um=100.0, min_mm2=1.0, small_slide_share=0.1)
SPLIT = dict(split_mult=3.0, split_disc_pitch=5.5, split_occ=0.9, split_core_ratio=0.5)
FLAGS = dict(flag_frag_frac=0.25, flag_pair_mult=1.8, flag_reach_um=200.0)
POINT = dict(point_bin_um=25.0, lattice_share=0.8, **SPLIT, **FLAGS)


def MDP(**kw):
    return sc.DetectParams(**{**DETECT, **kw})


def CV(v):
    return sc.count_valley(v, **VALLEY)


def HS(xy_um, pitch_um, **kw):
    return sc.hexagon_sections(xy_um, pitch_um, **{**HEX, **kw})


def PS(xy, pitch, p=None):
    return sc.point_sections(xy, pitch, p or MDP(), **POINT)


def ST(xy, sec, pitch):
    return sc.split_touching(xy, sec, pitch, MDP(), **SPLIT)


def RF(xy, sec, pitch):
    return sc.review_flags(xy, sec, pitch, **FLAGS)


UM = 25.0  # um per bin


def slide():
    """Two rows of three 12x14-bin sections ~21 bins apart; the middle top one torn into halves (6 and 5
    columns, both above min_area) 100 um apart; one 2x2 speck below min_area."""
    d = np.zeros((60, 110), int)
    for y0 in (5, 37):
        for x0 in (5, 40, 75):
            d[y0:y0 + 12, x0:x0 + 14] = 20
    d[5:17, 46:49] = 0              # tear: columns 46-48 empty -> halves 40-45 and 49-53
    d[30:32, 100:102] = 20          # speck, below min_area
    return d


P = MDP(open_px=0, close_px=0)


def merge(gaps, areas, **kw):
    g = np.full((len(areas) + 1,) * 2, np.inf)
    for (i, j), v in gaps.items():
        g[i, j] = g[j, i] = v
    return sc.merge_components(g, [0.0] + areas, UM, MDP(**kw))


# ---------------------------------------------------------------- hexagon_sections (tissue-domain detector)

PITCH = 18.0


def lattice(w_um, h_um, x0=0.0, y0=0.0, pitch=PITCH):
    """Hexagon centres (um) of a pointy-row lattice filling a w x h rectangle."""
    dy = pitch * np.sqrt(3) / 2
    rows = []
    for i in range(int(h_um // dy) + 1):
        xs = np.arange(0.0, w_um, pitch) + (pitch / 2 if i % 2 else 0.0)
        rows.append(np.c_[x0 + xs, np.full(len(xs), y0 + i * dy)])
    return np.vstack(rows)


def chip(lawn=True, seed=0):
    """A whole-chip export (synthetic): two tissue blocks (~2500 counts/bin) on a bare-chip lawn (~100) with sparse
    specks (1-10) beyond the lawn; lawn=False keeps tissue only (a slide already cut to the tissue outline)."""
    r = np.random.default_rng(seed)
    d = np.zeros((60, 110))
    if lawn:
        d[:40, :] = r.integers(1, 11, (40, 110)) * (r.random((40, 110)) < 0.3)
        d[10:60, 5:105] = r.lognormal(np.log(100), 0.3, (50, 100))
    for x0 in (15, 65):
        d[20:50, x0:x0 + 30] = r.lognormal(np.log(2500), 0.25, (30, 30))
    return d


def lumps(*groups, seed=0):
    """Flat count lists: (n, None) is n specks of 1-10 counts, (n, mu) n rounded lognormal counts around mu."""
    r = np.random.default_rng(seed)
    return np.concatenate([r.integers(1, 11, n) if mu is None else np.round(r.lognormal(np.log(mu), .25, n))
                           for n, mu in groups])


def test_detect_min_count_auto(tmp_path):
    """the earlier test_cli_min_count_auto on the library: detect(min_count_auto=True) reads the floor, ceils it for an
    integer raster, refuses a one-group or ambiguous raster with the reason, and refuses a second floor."""
    auto = MDP(min_count=None)

    def run(raster, tag):
        res = sc.detect(UM, auto, density=raster, min_count_auto=True, valley=VALLEY)
        sc.write_detection(res, tmp_path / tag / "out", UM)
        return res, sc.read_rows(tmp_path / tag / "out.sections.tsv")
    assert len(run(chip(), "a")[1]) == 2
    assert len(run(chip() / 1e4, "c")[1]) == 2                     # a float floor below 1 keeps the float
    t = CV(np.round(chip()))                                       # integer-valued raster: the floor is ceiled
    res, rows = run(np.round(chip()), "e")
    assert res["min_count_auto"] == int(np.ceil(t)) and res["params"].min_count == int(np.ceil(t)) and t != np.ceil(t)
    assert len(rows) == 2
    with pytest.raises(sc.NoFloor) as e:
        run(chip(lawn=False), "b")
    assert "one count group" in str(e.value) and "pass it with --min-count" in str(e.value)
    assert not (tmp_path / "b").exists()
    with pytest.raises(sc.NoFloor, match="ambiguous: a small high-count group") as e:
        run(lumps((5000, 100), (5000, 1500), (50, 15000)).reshape(201, 50), "h")
    assert "--min-count" in str(e.value)
    for mc in (50, 5):                                             # an explicit floor is still a second floor
        with pytest.raises(ValueError, match="both set the floor"):
            sc.detect(UM, MDP(min_count=mc), density=chip(), min_count_auto=True, valley=VALLEY)
    with pytest.raises(ValueError, match="density raster"):
        sc.detect(UM, auto, extent=chip(), cores=chip(), min_count_auto=True, valley=VALLEY)
    with pytest.raises(sc.MissingParam, match="sections.count_valley_depth"):
        sc.detect(UM, auto, density=chip(), min_count_auto=True, valley=dict(VALLEY, depth=None))


def test_detect_then_pin(tmp_path):
    """the earlier test_cli_detect_then_pin on the library: write_detection writes the tables, the fixture and the
    review figure; pin replays the merge against the reviewed grouping (merge values only)."""
    out = tmp_path / "out"
    paths = sc.write_detection(sc.detect(UM, P, density=slide()), out, UM, title="synthetic")
    for k in ("components", "sections", "fixture", "review"):
        assert (tmp_path / paths[k].split("/")[-1]).stat().st_size > 0, k
    assert paths["review"].endswith("out.review.png")
    rows = sc.read_rows(paths["sections"])
    torn = [r["components"] for r in rows if "," in r["components"]]
    assert len(rows) == 6 and len(torn) == 1, rows
    groups = tmp_path / "groups.txt"
    groups.write_text("# reviewed\n" + torn[0] + "\n")
    got = sc.pin(paths["fixture"], groups, P)
    assert got["disagree"] == [] and got["n_components"] == 7 and got["n_sections"] == got["n_reviewed"] == 6
    bad = sc.pin(paths["fixture"], groups, MDP(merge_gap_um=0))
    assert bad["disagree"] == [dict(i=bad["disagree"][0]["i"], j=bad["disagree"][0]["j"], reviewed="same", merged="different")]
    # pin reads the merge values only: every mask value may be missing
    merge_only = sc.DetectParams(**{k: (v if k.startswith("merge_") else None) for k, v in DETECT.items()})
    assert sc.pin(paths["fixture"], [tuple(int(c) for c in torn[0].split(","))], merge_only)["disagree"] == []
    with pytest.raises(sc.MissingParam, match="sections.detect_merge_min_jump"):
        sc.pin(paths["fixture"], groups, MDP(merge_min_jump=None))


# ---------------------------------------------------------------- point lattice (point_sections, split_touching, review_flags)
# (PITCH and lattice() are the hexagon_sections block's, above)


def _shapes(grid, specs):
    """Points of `grid` inside each (cx, cy, a, b) ellipse; part = index of the first ellipse holding the point."""
    part = np.full(len(grid), -1)
    for i, (cx, cy, a, b) in enumerate(specs):
        part[(((grid[:, 0] - cx) / a) ** 2 + ((grid[:, 1] - cy) / b) ** 2 <= 1) & (part < 0)] = i
    return grid[part >= 0], part[part >= 0]


def _one_each(s, part, shapes):
    """Each shape's majority section is its own and holds >= 98 % of it (the cut through a neck may cross a few points)."""
    maj = [np.bincount(s[part == c]).argmax() for c in shapes]
    assert len(set(maj)) == len(maj), maj
    assert all((s[part == c] == m).mean() >= 0.98 for c, m in zip(shapes, maj)), \
        [(s[part == c] == m).mean() for c, m in zip(shapes, maj)]


def _bridged_row(fragment=True):
    """Four 1000 x 700 um ellipses with 60 um of glass between their tips, crossed by a 36 um tissue strand along the row: ONE lattice
    component (the case only the disc opening can split); six apart and a 1600 x 1100 um ellipse (a big section with no neck), every
    gap 400 um so identify merges nothing; optionally a 200 x 140 um piece 100 um off the big one."""
    grid = lattice(9000, 4200)
    specs = [(1000 + 1060 * i, 1000, 500, 350) for i in range(4)] + [(1000 + 1400 * i, 2100, 500, 350) for i in range(6)] + \
            [(5000, 3400, 800, 550)] + ([(6000, 3400, 100, 70)] if fragment else [])
    xy, part = _shapes(grid, specs)
    strand = (np.abs(grid[:, 1] - 1000) <= 18) & (grid[:, 0] > 1000) & (grid[:, 0] < 4180)
    known = {tuple(q) for q in np.round(xy, 6)}
    add = np.array([q for q in grid[strand] if tuple(np.round(q, 6)) not in known])
    # the strand's own points belong to the row section they sit beside
    add_part = np.minimum(((add[:, 0] - 1000 + 530) // 1060).astype(int), 3)
    return np.vstack([xy, add]), np.r_[part, add_part]


def _points_run(path, out, x_col="1", y_col="2", units_per_um=1.0, p=None):
    xy = sc.read_points(path, x_col, y_col, units_per_um)
    return xy, sc.write_points(xy, PS(xy, PITCH, p), out)


def test_points_hex_file_header_columns_pin_catalog(tmp_path):
    """the earlier test_cli_points_hex_file_header_flags_pin_catalog on the library."""
    # six sections 250 um apart and a 0.05 mm2 piece 180 um off one: under the flag reach, and too shallow a gap jump for identify
    # to merge it (1.39 < merge_min_jump 1.5), so it stays its own section and is flagged
    specs = [(1000 + 1250 * i, 1000 + 950 * j, 500, 350) for j in range(2) for i in range(3)] + [(3500 + 500 + 180 + 150, 1000, 150, 105)]
    xy, part = _shapes(lattice(5000, 2600), specs)
    xy = xy * 2.0                                                   # half-micrometre units
    hexf = tmp_path / "hex.txt"                                     # punkst hex layout: key, x, y, then counts; no header
    hexf.write_text("".join(f"{i:08x}\t{x:.4f}\t{y:.4f}\t3\t12\t0 4\t1 8\n" for i, (x, y) in enumerate(xy)))
    out = tmp_path / "out"
    _, res = _points_run(hexf, out, units_per_um=2.0)
    sec = np.loadtxt(res["points"], dtype=int)
    assert len(sec) == len(xy) and len(np.unique(sec)) == 7, np.unique(sec)
    _one_each(sec, part, range(7))
    rows = sc.read_rows(res["sections"])
    assert [r["section_id"] for r in rows] == [f"S{i:02d}" for i in range(1, 8)]
    assert abs(float(rows[0]["bbox_x_max_um"]) - xy[sec == 0, 0].max() / 2) < 0.01   # um, not raw units
    assert all(abs(float(r["area_um2"]) - int(r["n_points"]) * 3 ** 0.5 / 2 * PITCH ** 2) < 0.01 for r in rows)
    flags = sc.read_rows(res["review_flags"])
    assert [(int(f["section"]), f["flag"], int(f["neighbour"])) for f in flags] == \
        [(int(sec[part == 6][0]), "possible_fragment", int(sec[part == 2][0]))], flags
    assert (tmp_path / "out.review.png").stat().st_size > 0
    groups = tmp_path / "groups.txt"                                # the fixture pins: nothing merged, so no groups
    groups.write_text("")
    f = np.load(res["fixture"])
    assert int(f["n"]) >= 1 and sc.pin(res["fixture"], groups, MDP())["disagree"] == []
    mapping = tmp_path / "mapping.tsv"                              # and sections.tsv feeds the catalog
    mapping.write_text("detection\tref_id\tstatus\tconfidence\tnotes\n"
                       + "".join(f"{r['section_id']}\tR{i}\tmapped\thigh\t\n" for i, r in enumerate(rows)))
    cat = sc.write_catalog(res["sections"], mapping, tmp_path / "cat.tsv")
    assert len(sc.read_rows(cat["catalog"])) == 7 and cat["excluded_path"].endswith("cat.excluded.tsv")
    tsv = tmp_path / "pts.tsv"                                      # a header row with y BEFORE x: columns by name
    tsv.write_text("id\ty_raw\tx_raw\textra\n" + "".join(f"c{i}\t{y}\t{x}\tz\n" for i, (x, y) in enumerate(xy)))
    _, res2 = _points_run(tsv, tmp_path / "out2", "x_raw", "y_raw", 2.0)
    assert (np.loadtxt(res2["points"], dtype=int) == sec).all()
    assert sc.read_rows(res2["sections"])[0]["bbox_x_max_um"] == rows[0]["bbox_x_max_um"]   # x not swapped
    for kw, why in ((dict(units_per_um=-2.0), "negative units"), (dict(x_col="x_raw", y_col="2"), "mixed name / index"),
                    (dict(x_col="nope", y_col="y_raw"), "unknown column")):
        with pytest.raises(ValueError):
            sc.read_points(tsv, **{**dict(x_col="x_raw", y_col="y_raw", units_per_um=2.0), **kw})
            raise AssertionError(f"accepted {why}")


def test_points_units_per_um_required(tmp_path):
    """the earlier test_points_units_per_um_from_profile: no 1.0 default for the coordinate units (which made half-micrometre
    coordinates twice the lattice pitch and refused); the units are a required value, and the stated units give the sections."""
    xy, _ = _shapes(lattice(3000, 1200), [(800, 600, 500, 350), (2200, 600, 500, 350)])
    path = tmp_path / "p.tsv"
    np.savetxt(path, np.c_[np.arange(len(xy)), xy * 2.0], delimiter="\t")
    with pytest.raises(sc.MissingParam) as e:
        sc.read_points(path)
    assert e.value.key == "units_per_um" and "sections.units_per_um" in str(e.value)
    _, res = _points_run(path, tmp_path / "flag", units_per_um=2.0)
    assert len(np.unique(np.loadtxt(res["points"], dtype=int))) == 2
    with pytest.raises(ValueError, match="regular lattice"):        # read as micrometres: twice the pitch apart, refused
        PS(sc.read_points(path, units_per_um=1.0), PITCH)


def test_lattice_type_ids_origin_and_nearest_fragment(tmp_path):
    """Lattice type survives holes and rotation; ids do not depend on input order; the raster origin is saved;
    the fragment rule reads the nearest neighbour."""
    rng = np.random.default_rng(0)
    hexl = lattice(2000, 2000)
    sq = np.stack(np.meshgrid(np.arange(0, 2000, PITCH), np.arange(0, 2000, PITCH)), -1).reshape(-1, 2)
    rot = np.array([[np.cos(0.3), -np.sin(0.3)], [np.sin(0.3), np.cos(0.3)]])
    for pts, want in ((hexl, 3 ** 0.5 / 2 * PITCH ** 2), (hexl @ rot.T, 3 ** 0.5 / 2 * PITCH ** 2), (sq, PITCH ** 2)):
        for drop in (0.0, 0.3, 0.5):                                # holes lower the neighbour count, not the directions
            keep = pts[rng.random(len(pts)) >= drop]
            assert abs(sc.lattice_cell_um2(keep, PITCH) - want) < 1e-9, (drop, sc.lattice_cell_um2(keep, PITCH))
    # same points in another order: same section for every point
    xy, _ = _bridged_row()
    perm = rng.permutation(len(xy))
    a, b = PS(xy, PITCH)["section"], PS(xy[perm], PITCH)["section"]
    assert (a[perm] == b).all()
    # nearest neighbour decides: a same-size twin closer than a big section means no fragment flag
    small, twin, big = lattice(360, 360), lattice(360, 360) + (360 + 160, 0), lattice(1500, 1500) + (-180 - 1500, 0)
    xy4 = np.vstack([small, twin, big])
    sec4 = np.repeat(np.arange(3), [len(small), len(twin), len(big)])
    assert all(k != "possible_fragment" for _, _, k, _, _, _ in RF(xy4, sec4, PITCH)), RF(xy4, sec4, PITCH)
    # points far from 0: the saved origin maps native coordinates onto the rasters
    two = np.vstack([lattice(800, 600, 10000, 20000), lattice(800, 600, 11300, 20000)])
    np.savetxt(tmp_path / "p.tsv", np.c_[np.arange(len(two)), two], delimiter="\t")   # key, x, y
    _, res = _points_run(tmp_path / "p.tsv", tmp_path / "out")
    f = np.load(res["fixture"])
    o, um = f["origin_um"], float(f["um_per_bin"])
    got = sc.assign_points(f["sections"], two[:, 0] - o[0], two[:, 1] - o[1], um)
    half = len(two) // 2
    assert len(set(got[:half])) == 1 and len(set(got[half:])) == 1 and got[0] != got[-1], np.unique(got)


def test_points_npz_raster_reproduces_sections_txt(tmp_path):
    """The saved raster is the POST-split one, in the final ids, so assign_points on it gives every input point its
    sections.txt id (the pre-split raster gave the four touching row sections one id)."""
    xy, _ = _bridged_row()
    np.savetxt(tmp_path / "p.tsv", np.c_[np.arange(len(xy)), xy + (5000, 7000)], delimiter="\t")   # key, x, y
    _, res = _points_run(tmp_path / "p.tsv", tmp_path / "out")
    txt = np.loadtxt(res["points"], dtype=int)
    f = np.load(res["fixture"])
    o, um = f["origin_um"], float(f["um_per_bin"])
    got = sc.assign_points(f["sections"], xy[:, 0] + 5000 - o[0], xy[:, 1] + 7000 - o[1], um) - 1
    assert len(np.unique(txt)) == 11 and (got == txt).all(), (np.unique(txt), (got != txt).sum())
    assert f["sections"].max() == len(sc.read_rows(res["sections"]))
    assert f["components"].shape == f["sections"].shape                   # one um_per_bin for both rasters


def test_missing_values_refuse():
    """the earlier test_no_profile_refuses: every step that needs a dataset value refuses with MissingParam (a ValueError,
    exit 4) naming sections.<key>; explicit values need nothing else; DetectParams has no defaults; no profile import."""
    xy = lattice(1500, 1000)
    none = sc.DetectParams(**{k: None for k in DETECT})
    calls = (
        ("hexagon_gap_um", lambda: sc.hexagon_sections(xy, PITCH)),
        ("hexagon_min_mm2", lambda: sc.hexagon_sections(xy, PITCH, gap_um=100.0)),
        ("count_valley_bins", lambda: sc.count_valley(np.arange(1, 50))),
        ("detect_min_count", lambda: sc.identify(UM, none, density=slide())),
        ("detect_extent_thresh", lambda: sc.identify(UM, none, extent=slide(), cores=slide())),
        ("detect_merge_gap_um", lambda: sc.merge_components(np.zeros((3, 3)), [0, 1, 1], UM, none)),
        ("point_bin_um", lambda: sc.point_sections(xy, PITCH, MDP())),
        ("detect_open_px", lambda: sc.point_sections(xy, PITCH, none, **POINT)),
        ("split_mult", lambda: sc.split_touching(xy, np.zeros(len(xy), np.int64), PITCH, MDP())),
        ("flag_frag_frac", lambda: sc.review_flags(xy, np.zeros(len(xy), np.int64), PITCH)),
        ("units_per_um", lambda: sc.read_points("never-read.tsv")),
    )
    for key, call in calls:
        with pytest.raises(sc.MissingParam) as e:
            call()
        assert e.value.key == key and f"sections.{key}" in str(e.value), (key, str(e.value))
        assert isinstance(e.value, ValueError) and isinstance(e.value, UserFixableError)
    with pytest.raises(TypeError):
        sc.DetectParams()
    # the small-slide share is needed only when no piece reaches min_mm2
    speck = lattice(630, 630)
    with pytest.raises(sc.MissingParam, match="sections.hexagon_small_slide_share"):
        sc.hexagon_sections(np.vstack([speck, speck + (2000, 0)]), PITCH, gap_um=100.0, min_mm2=1.0)
    # explicit glass rule: runs, the same answer whatever optional value is absent
    assert (sc.hexagon_sections(xy, PITCH, gap_um=100.0, min_mm2=1.0) == HS(xy, PITCH)).all()
    # check_params names the first missing field of a path before any work; from_values reads Parameter-file keys
    with pytest.raises(sc.MissingParam, match="sections.detect_row_gap_um"):
        sc.check_params(MDP(row_gap_um=None), "density")
    sc.check_params(MDP(extent_thresh=None, core_ratio=None), "density")
    sc.check_params(MDP(min_count=None, extent_thresh=None), "points")
    p = sc.DetectParams.from_values({"detect_" + k: {"value": v} for k, v in DETECT.items()}, merge_gap_um=0)
    assert p == MDP(merge_gap_um=0)
    with pytest.raises(TypeError):
        sc.DetectParams.from_values({}, no_such_field=1)
    assert set(sc.PARAM_DOCS) >= {"detect_" + k for k in DETECT} | {"count_valley_" + k for k in VALLEY} | \
        {"hexagon_" + k for k in HEX} | set(sc.POINT_KEYS)
    src = open(sc.__file__).read()
    assert "import profiles" not in src and "from_profile" not in src
