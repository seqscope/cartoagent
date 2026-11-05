"""Tissue-domain maps from punkst topic fits on a `fit prep` directory (library only; the tissue-domains pipeline wires it).

Modules (each adds itself; this file holds only this docstring):
  kit    the domain kit: coarse domains of a small-K fit, the gap-rule cut and the Tissue classes
  peel   the peel-and-refit loop: Tissue regions (beds) that return across seed fits, residue refits, two draws
  thin   small program domains and fragment pools of the fine model
  home   the home check: is a program's own pair 'program supported' in its domain
  tree   tree regions: a connectivity-constrained Ward tree in place of the peel

Inputs are `fit prep` directories (hexgrid.prep_paths: hex.txt, hex.json, hex.feature.stats.tsv, <model>.results.tsv)
and local punkst fits on them (docs/adr/0005-local-punkst-fits-on-catalog-extracts.md); raw FICTURE2 outputs are never
read. Gate values tuned on one dataset come from Parameter files (cartoagent.params; docs/adr/0006-parameter-files.md).
"""
