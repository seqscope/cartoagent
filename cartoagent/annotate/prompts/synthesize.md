TASK: write the report of the verify pass over the factors of one layer.

Layer: $layer
Tissue context: $tissue

Inputs (read all):
  $verdicts    the verified verdicts (verifier values are final; one row per factor)
  $anchor    the anchor map (when present)

Write a Markdown report to $report with:
1. HEADLINE COUNTS per verdict and per unit, the number of names the verifier corrected (upheld = 0), and the
   number of class disagreements (class_disagreement = 1).
2. NAME CHANGES: factor | proposed name | final label | second best | verdict | one line of evidence. Only rows the
   verifier corrected.
3. REAL-BUT-UNSTABLE factors: what program each appears to be and where it lives.
4. NOISE and TECHNICAL factors, with the evidence (both failures for NOISE).
5. FLAGGED FOR THE USER: class disagreements between annotator and verifier, low confidence, UNCERTAIN verdicts and
   open identities. These are never resolved silently.
6. CAVEATS, stated plainly: the territory is the model's view, not measured counts; cross-model stability is a
   proxy, not refit recovery; every name stays a DRAFT until the user approves it.
Numbers come from the verdicts table only. Be rigorous and concise; do not inflate confidence; where the evidence
is thin, say so. Your final message: a 3-line summary.
