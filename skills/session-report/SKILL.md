---
name: session-report
description: >
  Summarise the findings of a cartoagent Runbook (or of an exploratory session) as its Summary: a LOCAL,
  self-contained interactive HTML built with `cartoagent report init / check / build` from a YAML spec, with key
  messages as claims and honest statuses (supported / partial / not-supported / open), evidence tied to maps
  and to numbers read from TSV rows, caveats, open questions, commands and provenance, rebuilt each round with a
  diff against the previous one; writing rules (keep the uncertainty, never soften a verdict, decision first),
  "draft names" captions, print checks of manuscript items, and Summary images kept as display items (verified /
  unchecked / differs marks). Use for "summarize the findings", "what did we find today", "make a report",
  "write up where we are", "HTML summary", "what changed since last round", or at the end of a round of work.
---

# Session report (the Summary)

The report is a **local file**. Never upload or publish it (no Artifacts, gists, shared docs, S3). If sharing
seems useful, offer it in one line and wait. In the final message give the path; do not paste the HTML.

## Where things live

| What | Runbook (default) | No Runbook yet |
|---|---|---|
| spec | `<runbook>/summary/report.yaml` | `<scratch>/report.yaml` (`report init -o`) |
| HTML | `<runbook>/summary/report.html` | `report build -o <scratch>/report.html` |
| round snapshots (diff baseline) | `<runbook>/summary/report/history/` | next to the HTML |
| paths in the spec | relative to the Runbook folder (`results/...`) | relative to `base:` (`report init -o` writes `base: "."`, the spec's folder); keep that key: a spec without it resolves against the cartoagent checkout |

An exploratory session without a Runbook: keep it in scratch; do not create a Runbook uninvited, but offer to.

## Each round

1. **Collect:** the user's brief and key messages verbatim (`prompts/`, README), the choices described in the README, and the
   tables and maps under `results/`. **Read every PNG you will cite.**
2. **Start the spec:** `cartoagent report init --runbook <name>` (first round), else edit the existing spec and
   bump `round:`. Format: [reference/spec-format.md](reference/spec-format.md).
3. **Claims:** one per key message, in the user's words; the agent's own observations as separate claims titled
   "(agent observation)". No key messages yet: say so in `summary` and ask which observations to adopt.
4. **Status, honestly:** the user's message is a hypothesis; if the evidence contradicts it, say
   `not-supported` or `partial`. Never upgrade without new evidence; never delete a claim the user raised.
5. **Numbers from tables:** every number in prose is `{{num:<id>}}` defined by `tsv` + `row` (filters matching
   exactly one row) + `col` + `format`. A count no command writes: a small `metric value` TSV next to the spec
   (counts only, no statistics). A literal `value:` is flagged as unchecked.
6. **Caveats:** coverage and missing labels, DRAFT factor names (AI-generated in the Catalog), how ROIs were chosen and
   how many, panel gaps, which baseline was compared. Put a caveat before the conclusion it undercuts.
   **Names:** an item made with `--draft-names` (the command warns, and a `plot` provenance records
   `names_note: "draft names"`) gets "draft names" in its caption and in every claim citing it. Without approved names (no Names table, or draft rows only) captions
   say "AI-generated name (DRAFT)" or the item shows K only. Only names the user approved (`names approve`) appear
   without a qualifier.
7. **Questions:** what the user must decide, each linked to its claim; once answered, remove it and record the
   answer in the README.
8. **Check, then build:**
   ```bash
   cartoagent report check --runbook <name> --numbers    # fix every ERROR; justify or fix each WARNING
   cartoagent report build --runbook <name>
   ```
   Build re-reads every number from its TSV, so run `run.sh` first on a fresh checkout. Check the build line
   (claims, items, images, MB) against what you meant to include.
   **Print items:** when an item is also a manuscript figure of the Runbook's figures manifest (skill
   `display-items`), run `cartoagent figures check --runbook <name>` (size, text >= 5 pt, Arial, images >= 300 dpi)
   and give each such item's PASS / WARN / FAIL in the report. Link the print PDF with `pdf:`; the HTML shows the
   PNG. A failing print item is reported as failing, never left out silently.
   **Display items:** every image the Summary shows should be a display item, so a reader can rebuild it without
   an agent (skill `display-items`, section 10). Offer it for each image the spec cites; on the user's word run
   `cartoagent figures add <runbook>/results/<image>.png --runbook <name>`, then `cartoagent figures verify
   --runbook <name>`, before `report build`. `report check` warns about each image that is not a display item
   (a WebP copy in `summary/` is matched by its pixels) and each display item not verified; `--strict` makes these
   errors. `report build` puts a mark under each image that is a display item: verified (with the date of the
   check), unchecked, differs or failed. A differs or failed mark stays visible: say in the image's caption or a
   caveat what differs, and never drop the image to hide the mark.
9. **Report back:** the path, status counts, changes since the last round, open questions, and the state of each
   display item the page shows (and each image that is not one yet). Offer, do not perform, any sharing.

## Writing rules

Two rules outrank the rest:

1. **Keep the uncertainty.** A hedge, a stated confidence, a Verifier's issue note, an open question and a class
   disagreement are content. Never drop one to make the page cleaner. A claim resting on unverified evidence says
   so in the same sentence.
2. **Never soften a verdict.** A `not-supported` claim, a NOISE Verdict, an "unclear" label or a failing check
   reads the same after every revision. Softening a negative result is worse than clutter or jargon.

Then:

- **Decision first.** Order the page by what the reader decides: the claim and its status (and any decision the user
  recorded) first, the evidence that discriminates second, context last and labelled as context. Mass and
  composition shares are context for a claim about identity, not evidence for it.
- **Define before first value.** Explain every metric, threshold and status where it first appears (in the caption
  or the sentence beside it), with the column name once in parentheses: "share outside cells
  (`unsegmented_share`)". A code shown in a figure is decoded in its caption.
- **Quote agent and user text verbatim.** An Annotator or Verifier sentence, a user's key message, a note typed on a
  review page: mark it as a quote, say whose it is, and never rewrite it to fit these rules.
- **Plain sentences.** Spell out abbreviations at first use (Dataset ids, model ids and factor numbers are the
  reader's own words). Put the action in a verb. No sentence starts with a bare "This", "It" or "There is". Cut
  "Importantly", "Notably", "It is worth noting". Name the cause instead of "driven by". One claim, then one limit,
  in separate sentences. Every recommendation names an action and who takes it.
- **After a correction, re-read only the sections it touched** and remove what the patch left behind: a stale
  neighbouring value, a sentence still arguing the old claim, a cross-reference to the old state. That pass adds no
  new number (each number it drops must survive in a table or item the page names), keeps every hedge and softens no
  verdict.

## Status

| Status | When | Minimum evidence |
|---|---|---|
| `supported` | the evidence shows it, in the regions and layers it is about | one viewed item + one TSV number; caveats |
| `partial` | true only in some regions / layers / with a qualifier | evidence for both sides |
| `not-supported` | the evidence contradicts it | the contradicting item or number |
| `open` | not tested, or the data cannot answer it | `next:` says what would test it |

## Pitfalls

- `check` warns about percentages typed into text: cite `{{num:}}` instead (thresholds and quotes may stay).
- Exit 4 = spec errors: missing path, a row filter matching 0 or > 1 rows, undefined reference, bad status.
- Over `--warn-mb` (10 MB, the Runbook size warning): lower `--max-px`, drop raw rasters. `--no-cdn` for fully
  offline Sankeys; `--keep-going` only for drafts (say so); `--no-history` for a throwaway preview.
- Statistics are never computed for the report: cite the tables cartoagent wrote.
- A status upgraded or a negative call reworded between rounds without new evidence: the round diff shows it;
  restore the earlier wording.
- A figure with draft names whose caption omits "draft names" (`report check` warns; `--strict` makes it an
  error): redraw it with approved names, or fix the caption.
- A Summary image made by code with no record (`python -c`, a notebook, an edit by hand) cannot become a display
  item: `figures add` refuses and lists it. Remake it with a cartoagent command or a saved script that calls
  `cartoagent.record.write`, then add it.
- An image redrawn after it became a display item: the item still holds the old image, so its mark is about
  the old picture (a new WebP copy in `summary/` no longer matches any item, and `report check` says so).
  `figures remove` the item, add it again and verify.
- Run-specific facts belong in the Runbook's spec, not in this skill.
