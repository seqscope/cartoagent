TASK: ADVERSARIALLY VERIFY the proposed names of factors $factors ($n factors, $batch).
Your job is to REFUTE, not to agree. Default to flagging when the evidence does not clearly support the claim.
Your corrections are final; a disagreement on the kind of factor goes to the user.

Organism: $organism
Tissue context: $tissue
Layer: $layer

$isolation

How to read the evidence
$columns
$stability

$rubric

The proposed names come from the annotator (columns starting with proposed_). Re-read the evidence YOURSELF; do not
take the annotator's rationale as evidence.
$evidence
$anchor

For EACH factor, check the proposed name for these failure modes:
  a) a name built on marker genes that the territory column shows are essentially absent
  b) NOISE called (or the factor dismissed) only because its stability is low, while its neighbourhood is coherent
  c) RELIABLE-PROGRAM claimed when the company is attractor-only (factors many others also list) or biologically
     unrelated
  d) a role in a region asserted from an enrichment ratio alone, without support from the neighbours in that region
  e) a proposed name that the territory genes or the key genes cited do not actually support
  f) an identity the tissue context makes implausible (a cell type, stage or structure this tissue or Sample does
     not contain), unless the evidence clearly shows it
  g) a second-best name that is a rewording of the best name rather than a competing identity

Then give, for each factor:
  - verdict: RELIABLE-PROGRAM, REAL-BUT-UNSTABLE, UNCERTAIN or NOISE (the rubric above);
  - unit: CELL-IDENTITY, CELL-STATE-PROGRAM, TISSUE-NICHE or TECHNICAL;
  - upheld: true only when the proposed name, its kind (cell type, program or unresolved) and its second-best name
    survive every check; false whenever you find a real evidentiary problem;
  - issue: the specific evidentiary error (empty when upheld);
  - corrected_label, corrected_alias, corrected_second_best: the final values (copy the proposed ones when upheld;
    an empty corrected_second_best clears a rejected second-best name);
  - evidence: the numbers your call rests on.
A verdict of NOISE, or a unit of TECHNICAL, refutes a proposed cell type or program: set upheld to false.

$output
