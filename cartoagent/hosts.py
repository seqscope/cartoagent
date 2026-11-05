"""Where a Factor's signal sits within one Layer: whole-signal hosts, compartment means and gene hosts.

Pure functions on tables the command (`cartoagent hosts`, cartoagent/commands/hosts.py) loads: the hexagon table of
molecules.load_hexes (x y topK topP 0..K-1, one posterior column per Factor) and the Catalog's per-Sample pixel
pseudobulk (gene x Factor counts, `Dataset.pixel_pseudobulk`).

Whole-signal hosts (`signal_hosts`): for Factor k, every hexagon's lead Factor is taken EXCLUDING k itself (the
larger of the top two when k leads), and k's posterior is summed by that lead. `fraction` is the share of k's
posterior each lead carries; `hex_fraction` is the share of hexagons that lead leads (its base rate) and
`enrichment` = fraction / hex_fraction (1 = k sits on that lead no more than the lead's own frequency). A hotspot
describes a Factor's peak, not where most of it lives; this table describes the latter.

Compartment means (`compartments`): hexagons are grouped by their lead Factor (k excluded again) into named groups of
Factors (`--group NAME=K,K`; the first group listing a lead wins) and 'other'; per group the mean posterior of k,
its enrichment over the 'other' mean, the number of hexagons with posterior >= `high`, and the share of k's signal
the group's leads carry. A low Sample-level share can hide a program that is weak but spread over one compartment.

Gene hosts (`gene_hosts`): per Sample, a gene's level (per 10,000 counts of the Sample's pixel pseudobulk) and the
Factors that carry its counts, ranked. A program's genes can be high in several Samples while a different Factor
carries them in each (a Sample-private Factor absorbs a shared program).

Hexagons hold neighbouring cells, so a host is co-location within a hexagon, not the same cell.

Sources: carto-ops-custom scripts/ms_hosts.py (whole-signal hosts), ms_hex_compartments.py (compartment means),
ms_gene_hosts.py (gene hosts); see PROVENANCE.tsv.
"""

import numpy as np
import pandas as pd

from cartoagent.errors import UserFixableError

OTHER = "other"


def factor_columns(hexes):
    """Integer Factor columns 0..K-1 of a load_hexes table, in order."""
    ks = sorted(c for c in hexes.columns if isinstance(c, (int, np.integer)))
    if not ks or ks != list(range(len(ks))):
        raise UserFixableError("hexagon table has no Factor columns 0..K-1")
    return ks


def posterior_matrix(hexes):
    """(n_hex, K) float array of the Factor posteriors of a load_hexes table (NA -> 0)."""
    ks = factor_columns(hexes)
    return np.nan_to_num(hexes[ks].to_numpy(dtype=float))


def lead_excluding(P, k):
    """Lead Factor of every hexagon with Factor k left out (argmax over the other columns)."""
    Q = np.array(P, dtype=float, copy=True)
    Q[:, k] = -np.inf
    return Q.argmax(axis=1)


def parse_groups(specs, n_factors):
    """['NAME=K,K', ..] -> [(name, [K, ..])], in order. Names must be unique and not 'other'; K within 0..n-1."""
    out, seen = [], set()
    for s in specs or []:
        name, sep, ks = str(s).partition("=")
        name = name.strip()
        if not sep or not name or not ks.strip():
            raise UserFixableError(f"--group {s!r}: write NAME=K,K (e.g. crypt=6)")
        if name == OTHER or name in seen:
            raise UserFixableError(f"--group {s!r}: the name must be unique and not '{OTHER}'")
        try:
            members = [int(v) for v in ks.split(",") if v.strip()]
        except ValueError:
            raise UserFixableError(f"--group {s!r}: Factors must be integers") from None
        bad = [v for v in members if not 0 <= v < n_factors]
        if bad:
            raise UserFixableError(f"--group {s!r}: Factor(s) {bad} outside 0..{n_factors - 1}")
        seen.add(name)
        out.append((name, members))
    return out


def signal_hosts(P, k):
    """Whole-signal hosts of Factor k on a (n_hex, K) posterior matrix.

    Returns (summary, table): summary {n_hex, share (k's share of all posterior mass), mass (k's posterior sum)};
    table one row per lead j != k with lead_hexes > 0 or fraction > 0: lead, fraction, hex_fraction, enrichment,
    lead_hexes, sorted by fraction descending (rank 1 = the main host)."""
    P = np.asarray(P, dtype=float)
    n, K = P.shape
    if not 0 <= k < K:
        raise UserFixableError(f"Factor {k} outside 0..{K - 1}")
    if n == 0:
        return {"n_hex": 0, "share": float("nan"), "mass": 0.0}, pd.DataFrame(
            columns=["lead", "fraction", "hex_fraction", "enrichment", "lead_hexes", "rank"])
    lead = lead_excluding(P, k)
    w = P[:, k]
    mass = float(w.sum())
    by_lead = np.bincount(lead, weights=w, minlength=K) / max(mass, 1e-12)
    n_lead = np.bincount(lead, minlength=K)
    freq = n_lead / n
    rows = []
    for j in range(K):
        if j == k or (n_lead[j] == 0 and by_lead[j] == 0):
            continue
        rows.append({"lead": j, "fraction": float(by_lead[j]), "hex_fraction": float(freq[j]),
                     "enrichment": float(by_lead[j] / freq[j]) if freq[j] > 0 else float("nan"),
                     "lead_hexes": int(n_lead[j])})
    t = pd.DataFrame(rows, columns=["lead", "fraction", "hex_fraction", "enrichment", "lead_hexes"])
    t = t.sort_values(["fraction", "lead"], ascending=[False, True], kind="mergesort").reset_index(drop=True)
    t["rank"] = np.arange(1, len(t) + 1)
    total = float(P.sum())
    return {"n_hex": int(n), "share": mass / total if total > 0 else float("nan"), "mass": mass}, t


def compartment_of(lead, groups):
    """Compartment index per hexagon from its lead: the first group listing the lead, else len(groups) (other)."""
    comp = np.full(len(lead), len(groups), dtype=int)
    for i in reversed(range(len(groups))):          # the first group listing a lead wins
        comp[np.isin(lead, groups[i][1])] = i
    return comp


def compartments(P, k, groups, high=0.3):
    """Compartment means of Factor k: one row per group in order, then 'other'.

    Columns: compartment, leads (the group's Factors), n_hex, mean_posterior, enrichment_vs_other (mean / the
    'other' mean; NaN when the group is empty or the 'other' mean is 0), n_hex_high (hexagons with posterior >=
    high), signal_share (share of k's posterior on hexagons the group's leads lead)."""
    P = np.asarray(P, dtype=float)
    lead = lead_excluding(P, k) if len(P) else np.zeros(0, dtype=int)
    comp = compartment_of(lead, groups)
    v = P[:, k] if len(P) else np.zeros(0)
    mass = float(v.sum())
    names = [g for g, _ in groups] + [OTHER]
    leads = [",".join(map(str, ks)) for _, ks in groups] + [""]
    means, ns = [], []
    for i in range(len(names)):
        m = comp == i
        ns.append(int(m.sum()))
        means.append(float(v[m].mean()) if m.any() else float("nan"))
    base = means[-1]
    rows = []
    for i, nm in enumerate(names):
        m = comp == i
        ok = ns[i] > 0 and np.isfinite(base) and base > 0
        rows.append({"compartment": nm, "leads": leads[i], "n_hex": ns[i], "mean_posterior": means[i],
                     "enrichment_vs_other": means[i] / base if ok else float("nan"),
                     "n_hex_high": int((v[m] >= high).sum()),
                     "signal_share": float(v[m].sum()) / mass if mass > 0 else float("nan")})
    return pd.DataFrame(rows)


def read_pseudobulk(path):
    """Gene x Factor counts of a pixel pseudobulk (`Feature 0..K-1`, optionally gzipped) -> DataFrame indexed by
    gene with int Factor columns."""
    from cartoagent.tsv import read_tsv
    df = read_tsv(path)
    df = df.set_index(df.columns[0])
    df.index = df.index.astype(str)
    df.index.name = "gene"
    keep = [c for c in df.columns if str(c).lstrip("-").isdigit()]
    df = df[keep]
    df.columns = [int(c) for c in keep]
    return df.astype(float)


def gene_hosts(pb, genes):
    """Gene hosts on one Sample's pseudobulk (genes x Factors, counts).

    Returns one row per (gene, Factor with count > 0): gene, per10k (the gene's total per 10,000 counts of the
    pseudobulk), gene_count, factor, count, fraction (count / gene_count), rank (1 = the Factor carrying most).
    Genes missing from the pseudobulk are skipped (the caller reports them); a gene with no counts gets one row
    with factor -1."""
    total = float(pb.to_numpy().sum())
    rows = []
    for g in genes:
        v = pb.loc[g].to_numpy(dtype=float)
        s = float(v.sum())
        per10k = 1e4 * s / total if total > 0 else float("nan")
        order = np.argsort(-v, kind="mergesort")
        order = [j for j in order if v[j] > 0]
        if not order:
            rows.append({"gene": g, "per10k": per10k, "gene_count": s, "factor": -1, "count": 0.0,
                         "fraction": float("nan"), "rank": 0})
            continue
        for r, j in enumerate(order, 1):
            rows.append({"gene": g, "per10k": per10k, "gene_count": s, "factor": int(pb.columns[j]),
                         "count": float(v[j]), "fraction": float(v[j]) / s, "rank": r})
    return pd.DataFrame(rows, columns=["gene", "per10k", "gene_count", "factor", "count", "fraction", "rank"])
