# Review pages: what the user decides from

The user approves names from what you put in front of them: the `annotate view` page, the `annotate apply` report
(`<out>.annotations.html`), the change table, and the Summary of the round (`session-report`). These rules apply to
every one of them. The goal is that a reader meeting a term, a number or a section never has to leave the page to
understand it, and that the order of the page follows the decision.

## The local review page (`annotate view`)

```bash
cartoagent annotate view build <store> --evidence <out> [--verdicts <out>.verdicts.tsv] \
   [--maps <maps dir>] [--probes <probes dir>] [--cartoscope-url <url>] -o <view dir>
cartoagent annotate view serve <view dir> [--port 8765]
```

- One self-contained page in `<view dir>`. `serve` binds to 127.0.0.1 only and refuses any other host; the user
  opens it in their own browser on this machine. Never publish the page, never put it in an artifact, a gist or a
  shared drive.
- **The queue is ordered by doubt:** first the factors the Verifier corrected, those with a class disagreement and
  name collisions; then former Unresolved factors; then low confidence; then the rest.
- **Per factor:** the Verdict, the Annotator's and the Verifier's sentences verbatim, gene tables with genes that
  rank high only by enrichment (not in the territory) flagged, neighbours as links to their own cards, maps, a
  CartoScope link, and local probes.
- **Maps** come from the `--maps` folder: `cartoagent roi show -d <ds> -m <model> -k <K> -o <maps dir>/K<K>` (whole
  Sample) and `cartoagent draw factors ... --channels <K>` (a region). Look at every map before building the page.
- **CartoScope link:** `cartoagent cartoscope url -d <ds> [-s <sample>]` gives the launch URL. The user solos a factor in CartoScope's
  factor panel; no Bookmark is needed to review. Saving a Bookmark is a separate step, approved by the user for
  that Bookmark (`cartoscope-bookmark` skill).
- **Notes and decisions.** The page's "Download decisions" button (or the served page's own save) gives
  `notes.json` and `review_state.tsv`. Merge the notes with `cartoagent names merge <store> --labels <view
  dir>/notes.json --pass N`. A note is a pass in the Labels store, not an approval.

## Page order follows the decision

1. **The decision object first:** the proposed name and Verdict, who set them last (Annotator or Verifier), and any
   decision the user already recorded, all visible without scrolling.
2. **Discriminating evidence second**, strongest first: neighbour coherence, then cross-model stability, then the
   territory-against-enrichment check.
3. **Context last, and labelled as context:** mass and class profile. They may inform a rename; they never sit where
   a reader would take them as evidence of real versus noise.
4. A caveat sits before the conclusion it limits, not after it.

## The two rules that outrank the rest

1. **Keep the uncertainty.** A hedge, a stated confidence, a Verifier's issue note and a class disagreement are
   content. Never drop one to make a page cleaner. A claim that rests on unverified evidence says so in the same
   sentence.
2. **Never soften a verdict.** NOISE still reads NOISE after every revision. Softening a negative verdict is the worst
   outcome of an edit.

## Define before first use

- Explain every metric, threshold and badge where it first appears (a caption or the next sentence), not on a
  glossary page the reader must find.
- A code in a figure (`RP`, `RBU`) is decoded in that figure's caption.
- Give an internal column name once, in parentheses after its plain name ("cross-model stability (`xk_min`)"), and
  use the plain name after that.

## Sentences you write on the page

- No invented terms. If a phrase needs a definition and is not already in use, say the thing instead.
- Spell out every abbreviation at first use; drop any used only once. Dataset and model ids are the reader's own
  words and need no spelling out.
- Put the action in a verb: "the two runs did not find the same cell types", not "cross-run concordance is weak".
- Give every sentence a subject the reader can point at; do not open with a bare "this", "that", "it" or "there is".
- Every recommendation names an action and who takes it.
- Cut "Importantly", "Notably", "It is worth noting"; name the cause instead of "driven by"; make a heading say what
  its section answers; one claim, then one limit, in separate sentences.

## The verbatim zone

Text an agent or a person wrote (the Annotator's rationale, the Verifier's evidence and issue, a reviewer's note) is
evidence, not prose. Label it as quoted, say who wrote it, and never rewrite it to fit the rules above. Your caption
around it follows the rules; the words inside do not change.

## After corrections: one seam pass

When corrections have landed in a page written in one piece, re-read only the sections a correction touched, once,
and remove what local patches leave behind: a corrected value beside a stale neighbour, a sentence still arguing the
old claim, both the old and the new paragraph, a cross-reference to the old state. Freeze the evidence while you do
it: the pass adds no number, removes a number only when the same value stays in an adjacent table, keeps every
uncertainty, and never touches the verbatim zone.
