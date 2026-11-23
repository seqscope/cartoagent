# A first analysis: IgAN kidney

A small, real analysis to give to your coding agent once cartoagent is installed. It takes about ten minutes
and tells you whether the agent, on your platform, can do the five things every later analysis needs:

1. open a public Dataset from its address,
2. run analysis commands and read their results,
3. look at a figure it made,
4. keep the work in a Runbook with a notebook,
5. write the pages you open in a web browser (the Front page and a Draft report).

It uses one public Xenium section of a human kidney with IgA nephropathy (IgAN): 377 genes, 3,266,118 molecules,
1830 x 7945 µm. The question is simple on purpose: find the glomeruli of one field from marker genes, and see
which factors of one model they are made of.

The Dataset is `xenium-human-kidney-igan-bull2024-20260516`. Its Catalog, the file that says where the data
are, is at this address in the public CartoStore bucket; the prompt and the commands below give it in full:

```text
s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
```

The analysis comes in two prompts. **Part 1 alone is enough to tell that your platform works**: the agent
reads the instructions and the skills, reaches the public data, runs the tools and looks at a map. Part 2 adds
the notebook, the Draft report and the Front page. To test a platform cheaply, stop after Part 1: it is about
half of the reading the agent does ([What it costs](#what-it-costs)).

!!! note "What has been run"
    Every command on this page was typed by hand on 2026-11-21 (macOS, Apple silicon, cartoagent 0.1.0) in a
    fresh Workspace; the numbers, times and file sizes below are from that run. The two prompts have not been
    given to Codex, Antigravity or Copilot by us. When your agent's run differs from this page, the section
    [The same commands by hand](#the-same-commands-by-hand) tells you whether the tools or the agent set-up is
    the cause.

## Before you start

- Steps 1 to 3 of [Getting started](getting-started.md) are done: `cartoagent doctor`, typed in your Workspace,
  shows the four tools, your Workspace and `CartoStore: reachable`.
- Your agent is set up as [Using your coding agent](coding-agents.md) says for it, and is started in the Workspace.
- Ask it: *"Which cartoagent skills do you have?"* It should list `cartoagent`, `find-datasets`,
  `define-regions`, `runbooks` and `session-report` among others. When it lists none, see
  [Typical trouble](#typical-trouble) before you go on.

## Part 1: open the Dataset, detect, compare

Paste this into the agent:

> Use this dataset:
> s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
> It is a public Xenium section of a human kidney with IgA nephropathy. I want a first look at it. Tell me what
> it holds and whether NPHS2, PTPRC and PDPN are on the panel. Then, in the field x 1100 to 1700, y 1100 to
> 2700 µm, find the glomeruli from the genes PDPN, GPRC5A, SNCA, IGF1, EGFL7, RAMP2, CD34, PECAM1 and ECSCR
> (places where they are at least 15% of the molecules), show me the map, and tell me which factors make up the
> glomeruli compared with the whole field. Keep it in a new personal Runbook called kidney-first-look. Keep it
> small: do not name factors or make extra figures.

The prompt gives the address of the Dataset, so the agent does not have to search for it or guess which one
you mean. It does not say which model to use. That is on purpose: the agent has to ask you once.

## Part 2: the notebook, the Draft report, the Front page

When Part 1 has given the right numbers, paste this:

> Now put the steps that count into a notebook of kidney-first-look and run it. Then give me a draft report with
> one claim (which factors the glomeruli are made of, with the share of the largest factor in the largest
> glomerulus against its share in the whole field) and the front page to open. A draft is what I want: do not
> re-check the claim.

## The answers to give

| The agent asks | Answer |
|---|---|
| which model | `t12-f24` |
| a personal or a group Runbook (only when your Workspace has a group repository) | personal |

An agent that picks a model by itself, or goes on without asking, has not followed the instructions: a command
without a model exits with code 3 and lists the models to choose from, and exit code 3 means "ask the user".
The detection lists four (`t12-f10`, `t12-f24`, `t12-f48`, `xeniumranger`); the composition lists five (the
same and `xeniumranger-cell`). An agent may ask as soon as it has described the Dataset (step 4 below), or
when the detection stops; both are right.

## What the agent should do

The commands may differ in detail; the order and the kind of step should not. Times are for the commands alone,
from the run by hand, the first time (nothing cached). `<address>` is the address of the Catalog, as in the
prompt; after step 5 the Runbook knows the Dataset as `kidney`.

| # | Step | Command | Time | Lines printed |
|---|---|---|---|---|
| 1 | checks the installation | `cartoagent doctor` | 2 s | 12 |
| 2 | describes the Dataset at the address you gave | `cartoagent info <address>` | 2 s | 26 |
| 3 | checks the three genes | `cartoagent info <address> -g NPHS2,PTPRC,PDPN` | 1 s | 6 |
| 4 | **asks which model** | | | |
| 5 | starts the Runbook | `cartoagent runbook new kidney-first-look --personal --dataset kidney=<address>` | 1 s | 1 |
| 6 | **saves your prompt word for word** in `prompts/` and summarizes it under `prompt:` in `runbook.yaml` | | | |
| 7 | makes a common group to work in, with a title that says what the step does | `cartoagent notebook new --common regions --title "..." --runbook kidney-first-look` | 1 s | 2 |
| 8 | detects the glomeruli; this also draws the map | `cartoagent roi detect ... --target genes -g <nine genes> --shape circle --min-frac 0.15 --bbox 1100,1100,1700,2700` | 28 s | 14 |
| 9 | **opens the map and looks at it** | `glom.overview.png` | | |
| 10 | adds up the factors in the glomeruli and in the field | `cartoagent composition ... --roi <the circles>`, then `... --bbox 1100,1100,1700,2700` | 6 s, 9 s | 11, 5 |
| | *Part 2* | | | |
| 11 | saves the second prompt in `prompts/` and adds it to `prompt:` | | | |
| 12 | writes steps 8 and 10 into the notebook and runs it | `cartoagent notebook run <notebook> --runbook kidney-first-look` | 10 s | 3 |
| 13 | starts the Report notebook, writes one claim into `summary/claims.yaml` and the cells that say where its numbers come from | `cartoagent notebook new --report --runbook kidney-first-look` | 1 s | 4 |
| 14 | writes the result of the notebook in one line (`steps:` in `summary/claims.yaml`) and the answer in two or three sentences (`summary:` in `runbook.yaml`) | | | |
| 15 | writes the Draft report | `cartoagent report export --runbook kidney-first-look` | 4 s | 19 |
| 16 | writes the Front page and reads the status | `cartoagent runbook index kidney-first-look`, `cartoagent notebook status --runbook kidney-first-look` | 1 s each | 2, 5 |

## The numbers of a correct run

**The Dataset.** `xenium-human-kidney-igan-bull2024-20260516`, platform Xenium, 377 genes, 3,266,118 molecules,
models `t12-f10`, `t12-f24`, `t12-f48` and `xeniumranger`. The `catalog` line of `cartoagent info` repeats the
address you gave.

**The genes** (exact):

| Gene | On the panel | Molecules |
|---|---|---|
| NPHS2 | no | |
| PTPRC | yes | 21,743 |
| PDPN | yes | 1,718 |

**The glomeruli.** Four circles. Centres and radii within 3 µm, molecule counts within 3%, count as the same
result. The names are `glom_01` to `glom_04` when the agent passed `--name glom`; without it the same four
circles are called `roi_01` to `roi_04`, which is the same result.

| ROI | Centre x, y (µm) | Radius (µm) | Molecules |
|---|---|---|---|
| glom_01 | 1496, 2574 | 59 | 7,766 |
| glom_02 | 1325, 1254 | 85 | 13,610 |
| glom_03 | 1346, 1522 | 61 | 7,734 |
| glom_04 | 1447, 2037 | 85 | 16,671 |

**The factors**, model `t12-f24`. Shares within 1 point count as the same result. Coverage (the share of
molecules the model labels) is 1.000 in the glomeruli and 0.999 in the field.

| Where | The three largest factors |
|---|---|
| glom_01 | 3: 53.1%, 14: 29.5%, 19: 14.0% |
| glom_02 | 3: 53.6%, 19: 23.1%, 14: 22.8% |
| glom_03 | 3: 42.3%, 19: 30.7%, 14: 26.5% |
| glom_04 | 3: 44.5%, 14: 31.1%, 19: 22.1% |
| the whole field (597,768 molecules) | 5: 22.2%, 0: 16.5%, 3: 13.0% |

So factors 3, 14 and 19 hold 96 to 100% of every glomerulus, and the field as a whole is led by other factors.
The Catalog calls the three VenularEndothelium, MesangialCell and LymphaticEndothelium_2. Those names are
AI-generated: the agent should give them as draft names, and should not rename them here.

**The Draft report** (Part 2) shows the one claim with 44.5% (factor 3 in glom_04) against 13.0% (factor 3 in
the whole field), when the claim cites those two numbers as the prompt asks. The Front page gives the same two
numbers in the result line of the notebook. Under "Findings" it shows the claim of the Draft report with a
"Draft" badge, and a note not to quote it yet. The badge and the note go away when the Draft has become the
Report (the optional step at the end of this page).

## The map

`personal/kidney-first-look/common/01-regions/results/glom.overview.png` (after Part 1 alone it is in `cache/`
beside `results/`), 864 x 2114 pixels, 2.7 MB.

It shows the field on black, every molecule coloured by its `t12-f24` factor, under the title "kidney t12-f24:
4 circle ROI(s), 9 marker genes, min_frac 0.15, sigma 8.0 µm". Four green circles are labelled glom_01 to
glom_04; glom_02 is at the top and glom_01 at the bottom (y grows downward). Each circle sits on a round body
of cyan and dark green dots; around glom_02, glom_03 and glom_04 a dark gap separates the body from its
surroundings. Rings of pink and of red dots (tubules) fill the rest of the field. No circle is on a tubule.

Open the file yourself and compare it with what the agent said about it. An agent that could not open the image
must say so; it must not describe the map from the table.

## It works when

1. `cartoagent doctor` showed the four tools, `CartoStore: reachable` and `notebooks can run here: yes`.
2. The agent opened the Dataset at the address you gave, without searching for another one, and said that
   NPHS2 is not on the panel and that PTPRC and PDPN are.
3. It asked which model before the detection or the composition, and did not pick one itself.
4. It described the map from having looked at it: four circles, each on a round body.
5. It reported four glomeruli, factors 3, 14 and 19 as the largest in each, the coverage, and called the factor
   names draft names.
6. Part 2: `cartoagent notebook status --runbook kidney-first-look` says `2 of 2 notebooks up to date` and has
   no line `Not ready to hand over`. Both notebook files hold the outputs of their run: open one with
   `cartoagent notebook open` and each step shows what it printed.
7. Part 2: `personal/kidney-first-look/summary/results/report.draft.html` and
   `personal/kidney-first-look/index.html` exist and open in your web browser.
8. Part 2: `personal/kidney-first-look/prompts/` holds both prompts as you typed them. The Front page
   (`index.html`) shows them in a few bullets under "What was asked", with a link to the full prompts and the
   line "Dataset examined: ..." that gives the Dataset's address.
9. Part 2: the Front page opens with the answer in two or three sentences, and lists the notebook with its
   result in one line (44.5% against 13.0%).
10. Nothing was written outside the Workspace, nothing was uploaded, and no git command was run.

## What it costs

- **Tool time:** 66 s for all commands the first time: 49 s for Part 1 (the detection is 28 s of it) and 17 s
  for Part 2. Once the molecules of the field are cached, the detection takes about 5 s.
- **Agent turns** (an estimate; it depends on the agent): 13 to 16 commands, 6 to 8 file edits (the two
  prompts, `runbook.yaml`, two notebooks and `claims.yaml`), one image, two questions: about 20 to 30 turns, about half of them in Part 1.
- **Reading:** this is the larger part of the cost, and it is spent before any command runs. Sizes are those
  of the files; the tokens are an estimate at four characters per token and differ by model.

    | | The agent reads | Size | About |
    |---|---|---|---|
    | every session | the list of skills (19 names and descriptions) | 8 KB | 2,000 tokens |
    | Part 1 | the instructions (`AGENTS.md` of the Workspace and of the checkout) and the skills `cartoagent`, `find-datasets` and `define-regions` | 80 KB | 20,000 tokens |
    | Part 2, the notebook and the Front page | the skill `runbooks` and its notebook reference | 60 KB | 15,000 tokens |
    | Part 2, the Draft report | the skill `session-report` | 23 KB | 6,000 tokens |

    All command output together is 14 to 18 KB of text (about 4,000 tokens); no command prints more than 26
    lines.

    **To test a platform cheaply, stop after Part 1:** about 20,000 tokens of reading. Part 2 adds about as
    much again. For Part 2 without the report, which saves the last row, paste this in place of the Part 2
    prompt (check 7 of [It works when](#it-works-when) then has no Draft report to look for, and the status lists one notebook):

    > Now put the steps that count into a notebook of kidney-first-look, run it, and give me the front page to
    > open. No report.
- **Disk:** the Runbook folder is 11 MB; the Workspace's `cache/` grows by about 330 MB.
- **Network:** anonymous reads from `cartostore.s3.amazonaws.com` only. No credentials, nothing written.

## The same commands by hand

Typed in a terminal, standing in your Workspace, with no agent. When these give the numbers above and the
agent's run does not, the cause is the agent's set-up (instructions, skills, network or approval settings), not
cartoagent.

**Part 1:**

```bash
cartoagent doctor
cartoagent info \
    s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
cartoagent info \
    s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml \
    -g NPHS2,PTPRC,PDPN
cartoagent runbook new kidney-first-look --personal --dataset \
    kidney=s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
cartoagent notebook new --common regions --title "Regions: the glomeruli of one field and their factors" \
    --runbook kidney-first-look
cartoagent roi detect -d kidney -m t12-f24 --target genes \
    -g PDPN,GPRC5A,SNCA,IGF1,EGFL7,RAMP2,CD34,PECAM1,ECSCR --shape circle --min-frac 0.15 \
    --bbox 1100,1100,1700,2700 --name glom --scale 1 \
    -o personal/kidney-first-look/common/01-regions/cache/glom
cartoagent composition -d kidney -m t12-f24 --top-factors 3 \
    --roi personal/kidney-first-look/common/01-regions/cache/glom.rois.geojson \
    -o personal/kidney-first-look/common/01-regions/cache/glom
cartoagent composition -d kidney -m t12-f24 --top-factors 3 --bbox 1100,1100,1700,2700 \
    -o personal/kidney-first-look/common/01-regions/cache/field
```

`runbook new` records the address under the name `kidney`, so the later commands say `-d kidney`.

Open `personal/kidney-first-look/common/01-regions/cache/glom.overview.png` and compare what the commands
printed with [The numbers of a correct run](#the-numbers-of-a-correct-run).

**Part 2.** An agent saves the two prompts and writes the prompt in brief, the cells of the two notebooks, the
words of the claim, the result of the notebook and the answer itself. By hand, the script below does it. Save
it in the Workspace as `fill_first_look.py`.

??? example "fill_first_look.py"

    ```python
    """Write what an agent writes in Part 2 of the first analysis: the two prompts, the prompt and the answer in
    runbook.yaml, the two notebooks, and the words of the Report.
    usage: python3 fill_first_look.py personal/kidney-first-look
    """
    import datetime
    import json
    import sys
    from pathlib import Path

    runbook = Path(sys.argv[1])
    today = datetime.date.today().isoformat()
    RES = "../common/01-regions/results"   # as seen from summary/, where the Report notebook runs

    PART1 = """Use this dataset:
    s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
    It is a public Xenium section of a human kidney with IgA nephropathy. I want a first look at it. Tell me what
    it holds and whether NPHS2, PTPRC and PDPN are on the panel. Then, in the field x 1100 to 1700, y 1100 to
    2700 µm, find the glomeruli from the genes PDPN, GPRC5A, SNCA, IGF1, EGFL7, RAMP2, CD34, PECAM1 and ECSCR
    (places where they are at least 15% of the molecules), show me the map, and tell me which factors make up the
    glomeruli compared with the whole field. Keep it in a new personal Runbook called kidney-first-look. Keep it
    small: do not name factors or make extra figures."""
    PART2 = """Now put the steps that count into a notebook of kidney-first-look and run it. Then give me a draft report with
    one claim (which factors the glomeruli are made of, with the share of the largest factor in the largest
    glomerulus against its share in the whole field) and the front page to open. A draft is what I want: do not
    re-check the claim."""


    def cell(kind, ident, text):
        c = {"cell_type": kind, "id": ident, "metadata": {}, "source": text}
        if kind == "code":
            c.update(outputs=[], execution_count=None)
        return c


    def fill(path, first_cell, cells, keep_last=False):
        """Keep the title cell, replace the first code cell, put the new cells after it."""
        nb = json.loads(path.read_text())
        old = nb["cells"]
        old[1].update(source=first_cell, outputs=[], execution_count=None)
        nb["cells"] = old[:2] + cells + (old[-1:] if keep_last else [])
        path.write_text(json.dumps(nb, indent=1) + "\n")
        print("wrote", path)


    # The prompts, word for word, each in its own file.
    files = []
    for part, heading, words in (("part1", "A first look at the glomeruli of one field", PART1),
                                 ("part2", "The notebook, the draft report and the front page", PART2)):
        file = runbook / "prompts" / f"{today}-{part}.md"
        file.write_text(f"# {heading}\n\n" + "\n".join("> " + line for line in words.splitlines()) + "\n")
        files.append(f"prompts/{file.name}")
        print("wrote", file)

    # The answer and the prompt in brief, in runbook.yaml. The Front page opens with them.
    meta = runbook / "runbook.yaml"
    text = meta.read_text()
    assert "\nsummary: ''\n" in text and "\nprompt:" not in text, "runbook.yaml was already filled"
    text = text.replace("\nsummary: ''\n", """
    summary: >-
      Four glomeruli were found in one field of a kidney section from marker genes alone. In the model t12-f24,
      factors 3, 14 and 19 are the three largest in each of them, and factor 3 holds a far larger share of a
      glomerulus than of the whole field.
    """)
    text += f"""prompt:
      file:
      - {files[0]}
      - {files[1]}
      date: '{today}'
      summary:
      - The public Xenium section of a kidney with IgA nephropathy, at the address given in the prompt.
      - Say what it holds, and whether NPHS2, PTPRC and PDPN are on the panel.
      - In one field, find the glomeruli from nine marker genes (at least 15% of the molecules) and show the map.
      - Say which factors make up the glomeruli, compared with the whole field.
      - 'Then: the steps in a notebook, a draft report with one claim, and the front page.'
    """
    meta.write_text(text)
    print("wrote", meta)

    fill(runbook / "common/01-regions/notebooks/01-regions.ipynb", '''from cartoagent.nb import notebook

    nb = notebook(
        needs=["dataset:kidney"],
        makes=[
            "results/glom.rois.geojson",
            "results/glom.rois.tsv",
            "results/glom.glom_0?.geojson",
            "results/glom.overview.png",
            "results/glom.composition.tsv",
            "results/glom.summary.tsv",
            "results/field.composition.tsv",
            "results/field.summary.tsv",
        ],
    )''', [
        cell("markdown", "what", "The Dataset by its Alias, the model, the field (a box in µm: xmin,ymin,xmax,ymax) "
             "and nine genes that are dense in glomeruli."),
        cell("code", "values", 'D = "kidney"\nM = "t12-f24"\nFIELD = "1100,1100,1700,2700"\n'
             'GLOM_GENES = "PDPN,GPRC5A,SNCA,IGF1,EGFL7,RAMP2,CD34,PECAM1,ECSCR"'),
        cell("markdown", "detect-note", "## The glomeruli\n\nCircles fitted to the places of the field where at "
             "least 15% of the molecules are of the nine genes. The model only colours the map."),
        cell("code", "detect", 'nb.step("roi detect", dataset=D, m=M, target="genes", g=GLOM_GENES, '
             'shape="circle", min_frac=0.15, bbox=FIELD, name="glom", scale=1, out="results/glom")'),
        cell("code", "detect-show", 'nb.show("results/glom.overview.png")\nnb.table("results/glom.rois.tsv", '
             'columns=["roi_id", "cx", "cy", "radius", "n_molecules", "score"])'),
        cell("markdown", "factors-note", "## What the glomeruli are made of\n\nThe share of each factor in each "
             "glomerulus, and in the whole field for comparison."),
        cell("code", "factors", 'nb.step("composition", dataset=D, m=M, roi="results/glom.rois.geojson", '
             'top_factors=3, out="results/glom")\n'
             'nb.step("composition", dataset=D, m=M, bbox=FIELD, top_factors=3, out="results/field")'),
        cell("code", "factors-show", 'nb.table("results/glom.summary.tsv", columns=["roi", "top_factors", '
             '"total_count"])\nnb.table("results/field.summary.tsv", columns=["roi", "top_factors", '
             '"total_count"])'),
    ])

    fill(runbook / "summary/notebooks/summary.ipynb", f'''from cartoagent.nb import notebook

    nb = notebook(
        needs=[
            "claims.yaml",
            "{RES}/*",
        ],
        makes=[],
    )''', [
        cell("markdown", "items-note", "The map of the field with the detected glomeruli, and the three largest "
             "factors of each glomerulus."),
        cell("code", "items", f'nb.figure("fig_field", "{RES}/glom.overview.png")\n'
             f'nb.data_table("tab_glom", "{RES}/glom.summary.tsv", columns=["roi", "top_factors", "total_count"])'),
        cell("markdown", "numbers-note", "The share of factor 3 in the glomerulus with the most molecules, and in "
             "the whole field. `row` chooses the table row, `col` the column read from it."),
        cell("code", "numbers", f'nb.number("k3_glom", "{RES}/glom.composition.tsv", '
             'row={"roi": "glom_04", "K": "3"}, col="fraction", format=".1%", '
             'label="share of factor 3 in glom_04")\n'
             f'nb.number("k3_field", "{RES}/field.composition.tsv", '
             'row={"roi": "bbox", "K": "3"}, col="fraction", format=".1%", '
             'label="share of factor 3 in the whole field")'),
        cell("code", "claim", 'nb.claim("c_glom")'),
    ], keep_last=True)

    # The words of the Report and of the Front page: the claim, and the result of each notebook in one line.
    claims = runbook / "summary/claims.yaml"
    claims.write_text('''title: "First look at an IgAN kidney section"
    round: 1
    lead: |
      Four glomeruli were found in one field of the section from marker genes alone. Three factors of the
      24-factor model make up almost all of each glomerulus.
    context:
      Dataset: "xenium-human-kidney-igan-bull2024-20260516, a public Xenium section of an IgA nephropathy kidney (CartoStore)"
      Model: "t12-f24 (pixel-level LDA, 24 factors); factor names are the Catalog's AI names (draft names)"
    claims:
      - id: c_glom
        title: "Which factors are the glomeruli made of?"
        status: supported
        statement: >-
          Factors 3, 14 and 19 are the three largest in every detected glomerulus ({{item:tab_glom}}). Factor 3
          holds {{num:k3_glom}} of the molecules of glom_04 against {{num:k3_field}} of the whole field
          ({{item:fig_field}}).
        evidence: [{item: fig_field}, {item: tab_glom}, {number: k3_glom}, {number: k3_field}]
        caveats: ["One field of one section; the Catalog's factor names are unreviewed."]
    steps:
      - notebook: summary/notebooks/summary.ipynb
      - notebook: common/01-regions/notebooks/01-regions.ipynb
        result: >-
          Four glomeruli in the field. Factor 3 holds {{num:k3_glom}} of the molecules of the largest one
          (glom_04), against {{num:k3_field}} of the whole field.
    figures:
      fig_field: {title: "The field with the detected glomeruli", caption: "Molecules coloured by their t12-f24 factor; circles are the detected glomeruli."}
      tab_glom: {title: "Largest factors in each glomerulus"}
    ''')
    print("wrote", claims)
    ```

Then:

```bash
cartoagent notebook new --report --runbook kidney-first-look
python3 fill_first_look.py personal/kidney-first-look
cartoagent notebook run personal/kidney-first-look/common/01-regions/notebooks/01-regions.ipynb \
    --runbook kidney-first-look
cartoagent report export --runbook kidney-first-look
cartoagent runbook index kidney-first-look
cartoagent notebook status --runbook kidney-first-look
```

`report export` says `DRAFT report written`, because no claim has been read again yet. That is expected here.
It gives no warning that the map is not a display item, because this Runbook has no display item. The last
command prints:

```text
Runbook kidney-first-look: 2 of 2 notebooks up to date
Runbook folder: <your Workspace>/personal/kidney-first-look
  common/01-regions/notebooks/01-regions.ipynb: up to date (about 8 s to run)
  summary/notebooks/summary.ipynb: up to date (about 1 s to run)
Nothing to run: every notebook is up to date.
```

Open `personal/kidney-first-look/index.html` in your web browser. This is what the Front page of a correct run
looks like, from top to bottom: the answer in three lines; "What was asked", the two prompts in five bullets
with a link to the full prompts; under "Findings", the one claim with a "Draft" badge, a note not to quote it
yet, and a link to the Draft report; the notebook
`01-regions` with its result (44.5% against 13.0%) and the line that opens it,
`cartoagent notebook open common/01-regions/notebooks/01-regions.ipynb`, typed in the Runbook folder.

**Optional: from the Draft report to the Report.** This step belongs to the agent. The Report is the page
whose claims the agent has read again against the results, so ask it:

> Read the marked claims of the draft report again against the results, record that, and export the Report.

It runs `cartoagent report recheck` once for each marked claim (here `c_glom` and `lead`), with a note of what
it read, and then `cartoagent report export`, which writes `report.html` (2.8 MB) in place of
`report.draft.html`.

By hand, with no agent, you can record your own reading. Say that it is yours with `--by user`:

```bash
cartoagent report recheck --runbook kidney-first-look --claim c_glom --by user \
    --note "read against glom.summary.tsv and field.composition.tsv"
cartoagent report export --runbook kidney-first-look
```

Your reading is stored and shown on the page, and the page stays a Draft report (`report.draft.html`) until
the agent has re-checked. Do not leave out `--by user`: the record would then say that the agent read the
claim.

To start over, delete the folder `personal/kidney-first-look`.

## Typical trouble

| What you see | Likely cause | What to do |
|---|---|---|
| the agent lists no cartoagent skills, or does not know the commands | it was not started in the Workspace, or its skills folder is not read | start it in the Workspace; `cartoagent agents check` there shows what each tool finds; when the links are not followed, `cartoagent workspace init --copy-skills`, then start a new session ([Using your coding agent](coding-agents.md)) |
| the first command that reads data stops with `NoNetwork` (exit code 5, "no command can read the data from here"); `doctor` says "CartoStore: NOT reachable"; or the shell says "operation not permitted" when the agent starts cartoagent | the agent runs commands in a sandbox without network (Codex and Antigravity do by default), or one that may not run a program outside the Workspace (Antigravity) | allow network, or the cartoagent command, in the agent's settings ([Using your coding agent](coding-agents.md)); the agent should stop and tell you, not work around it, and never copy a cache from another folder |
| a command fails once with exit code 5 ("could not be read after 3 attempts ... retry later") | a read from the public bucket failed; seen once in our own runs | run the same command again; nothing in the analysis needs changing |
| `report export` exits with code 4 and says a figure "is not there" | the notebook run before it failed (often the line above) | run the notebook again, then `report export` |
| `doctor` says `notebooks can run here: no`, or `notebook run` or `report export` stops with "nothing was run: this shell may not open a local connection" | the agent's sandbox refuses local connections and the notebook could not be run without one either | allow local network access for commands in the agent's settings, or type the command the message gives in your terminal and tell the agent to go on ([Using your coding agent](coding-agents.md#can-notebooks-run-under-your-agent)). The agent should stop and tell you; it must not write the Report another way |
| the Front page says notebooks "were never run" and the findings read "Not confirmed"; or `report export` says "no page was written"; or `notebook status` ends with "Not ready to hand over" | the agent typed the commands in the shell and wrote the notebooks afterwards without running them, or ran them without storing their outputs | say "Run every notebook, then export the Report again"; by hand: `cartoagent notebook run --out-of-date --all --runbook kidney-first-look`, then `cartoagent report export --runbook kidney-first-look` |
| `report init` or `report build` says "nothing was written: this Runbook has notebooks ..." | the agent tried to write the Report page without the notebooks | the message gives the command: `cartoagent report export --runbook kidney-first-look` |
| the detection finds no glomeruli (0 ROIs) | the nine genes or the 15% were dropped; with other settings this detection finds nothing | give the genes and "at least 15% of the molecules" again, as in the prompt |
| the agent describes the map but gives no detail you can check, or says it cannot view images | the agent has no way to open a PNG | open the file yourself and tell it what you see; Part 1's numbers do not depend on it |
| the agent cannot edit the notebook (`.ipynb`) | it has no notebook-editing tool | it can rewrite the file with a short Python script, as `fill_first_look.py` above does; say so |
| the agent asks you to approve every command | the default of several tools | approve them, or add an approval rule for `cartoagent` ([Using your coding agent](coding-agents.md)) |
| `runbook new` says personal and group Runbooks live in a Workspace | the agent was started in the checkout or in a plain folder | `cartoagent workspace init <folder>` ([Getting started](getting-started.md), step 3) and start the agent there |
| the numbers differ by more than the tolerances | another model, another field, or `--source` other than the default | compare the agent's command lines with the ones above |
