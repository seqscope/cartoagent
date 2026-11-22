# A Runbook keeps its prompt first, and is read in three pages

A Runbook folder had four overlapping overviews (`README.md`, `index.html`, `guide.html`, the Report) and an HTML
copy of every notebook, and none of them said what the Runbook was asked to do. The user decided (2026-11-21):

- **A Runbook is reproducible in the rough sense:** someone who gives a similar prompt to an agent gets similar
  results. So the prompt is the first thing a Runbook keeps: word for word in `prompts/`, and in brief under
  `prompt:` in `runbook.yaml` (file, agent, date, 4-6 bullets). A prompt written down afterwards carries the
  label "not a verbatim prompt; reconstructed post-hoc". Exact reproduction is the notebooks' matter.
- **Three pages for a web browser, written by cartoagent:** the Front page `index.html` (the answer, what was
  asked with a link to the full prompt, the findings with their numbers, each notebook with its key result and
  the line that opens it, the commands that run it again, things to ask the agent), the Prompt page
  `prompt.html` (the prompts, verbatim) and the Report `summary/results/report.html`.
- **Pages link only to pages and result files; notebooks link only to notebooks.** A browser shows an `.ipynb`
  as raw text, and a page opened inside JupyterLab is broken. The notebooks hold everything; the pages
  summarize. The Report names the notebook and cell that made a figure as plain text.
- **A notebook is opened with one line,** `cartoagent notebook open <path in the Runbook folder>`, which the
  Front page prints for each notebook.
- **The Report notebook is the way in on the notebook side:** cartoagent keeps its first cell (the prompt in
  brief, and the steps linked to their notebooks) up to date.
- **No `README.md`, no `guide.html`, no HTML page of a notebook, no status box.** The docs site builds a
  Runbook's entry from its three pages. What is out of date is answered by `cartoagent notebook status`.
- **One hand-written guide,** `docs/guides/working-with-an-agent.md`, with the public Runbook
  `compare-models-kidney` as its example, in place of a generated guide in every Runbook. Each Front page adds
  a few sentences to give the agent, in that Runbook's own names (`asks:` in `runbook.yaml`).
- **The claims answer the questions of the prompt, and nothing else.** The key result of each notebook is a
  `result:` line under `steps:` in `summary/claims.yaml`.
- **The same structure for every Runbook, whichever agent made it,** is held by the code that writes the pages,
  by `cartoagent runbook check`, and by the skill `runbooks` with the template.

This replaces the Runbook README of ADR 0003 and ADR 0012, the README as a place where steps are written (ADR
0011), and the rule of an earlier Front page that it shows no numbers. The small image copies that ADR 0015
kept in `summary/` for the README are shown by no page now; whether to keep writing them is not decided.
