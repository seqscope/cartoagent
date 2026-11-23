# Working with an agent on a Runbook

In cartoagent you do an analysis by writing to a coding agent (Claude Code, Codex, Antigravity, Copilot or
another one) in plain words. This page is about what to write: the first prompt, the questions to ask while you
read the results, and what to say when the agent gets something wrong. Nothing here depends on which agent you
use; [Using your coding agent](../coding-agents.md) has the settings each one needs.

The example is the public Runbook `compare-models-kidney`. It takes one section of human kidney and compares
three models of it. A model here is one way of giving every pixel of the section a label: the 48 factors of an
LDA fit (t12-f48), the cell types of an snRNA-seq reference, or the cell clusters of Xenium Ranger. The Runbook
is the folder `runbooks/compare-models-kidney` of the cartoagent checkout. Open its `index.html` in a web browser
and keep it beside this page.

## What a Runbook is

A Runbook is the record of one analysis, in one folder: the prompt you gave, the notebooks that do the work, and
three pages to read in a web browser.

```text
compare-models-kidney/
  index.html       the front page: what was asked, what was found, how it was done
  prompt.html      the full prompt
  summary/         the Report (summary/results/report.html) and the notebook that makes it
  common/          the notebooks, one folder for each step of the analysis
  prompts/         the prompt as a text file
  runbook.yaml     the name, the Datasets and the prompt in brief
  names/           the name given to each label of each model
  markers.tsv      the marker genes used for the scores (a file of this analysis only)
```

The notebooks hold everything: every command, table and figure. The pages summarize them, and link only to each
other.

A Runbook can be repeated in two ways. Run its notebooks again and you get the same files; the front page lists
the commands under "Run it again". Or give a similar prompt to an agent, and you should get a similar analysis:
the same conclusions, though not the same numbers to the last digit. The rest of this page is about the second
way.

## Writing the prompt

This is the prompt of `compare-models-kidney`. It is also on the Runbook's prompt page.

> Use this dataset: s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml
>
> It has five projections: Xenium Ranger (from its cell segmentation), an snRNA-seq projection, and three LDA
> fits (t12-f10, t12-f24, t12-f48). Compare three of them, t12-f48 (FICTURE2 LDA, 48 factors), the snRNA-seq
> projection and Xenium Ranger, in two regions: (a) the glomeruli and (b) the immune infiltrate in the middle of
> the section.
>
> For each region separately, compare objectively:
> (i) how well each model characterizes the key cell types and gene programs;
> (ii) how similar or different the models' pixel-level labels are;
> (iii) the advantages and disadvantages of each model for glomerular and immune cell types and programs.
> If there is a clear winner, say so; if not, describe the quantitative evaluation in detail.
>
> Don't rely on the factor and cluster names stored with the dataset; they may be outdated. Name every label of
> each model from its genes.
>
> For each region, show dot plots of marker genes by label, crosstabs of t12-f48 against each of the other two
> models, and Sankey flows between the three models. Put the factor or cluster number on every label.

The front page marks this prompt "not a verbatim prompt; reconstructed post-hoc". The analysis was first done
over a longer conversation, and the prompt was written afterwards to ask for the same analysis in one request.

The prompt says six things.

1. **The data.** The address in the first line names one Dataset. Without it the agent has to search, and may
   pick another kidney section.
2. **What to compare, and where.** Three of the five models, and two regions. "Compare the models" would leave
   both choices to the agent.
3. **The questions.** Each of (i), (ii) and (iii) is answered on the front page under its own heading: (i) once
   for the glomeruli and once for the infiltrate, (ii) once, (iii) once.
4. **What counts as an answer.** "If there is a clear winner, say so; if not, describe the quantitative
   evaluation in detail" asks for a verdict with numbers behind it. The Runbook answers "t12-f48" for the
   infiltrate and "no clear winner" for the glomeruli, each with its scores.
5. **What not to trust.** The names stored with a Dataset are usually written by an AI model, and nobody has
   checked them. So the second step of this Runbook names every label of each model from its genes.
6. **The figures.** The prompt names each kind of figure and what must be on it. Without this the agent chooses
   its own figures, and you ask for these afterwards, one prompt at a time.

The prompt does not say how to score the models. The agent chose a score and explained it on the front page,
under "How the regions and scores were made". If you have a score in mind, name it: the numbers of two runs can
be compared only when both used the same score.

For your own analysis, put one more line first, with a name of your choice:

> Start a personal Runbook called igan-models.

A personal Runbook is kept in your Workspace, the folder where you start the agent
([Getting started](../getting-started.md), steps 3 and 5).

## What the agent does with it

The agent creates the Runbook folder and saves your prompt in `prompts/`, word for word. Then it does the
analysis in steps, one notebook for each. In `compare-models-kidney` there are five:

| Notebook | What it does |
|---|---|
| `01-regions` | finds the glomeruli and the infiltrate from marker genes |
| `02-annotation-evidence` | names every label of each model from its genes |
| `03-region-tables` | counts the molecules of each label in each region |
| `04-scores` | scores the models, and measures how much they agree |
| `05-flows-dotplots` | draws the dot plots, the crosstabs and the Sankey flows |

Last, it writes the findings, makes the Report, and writes the front page.

On the way you are asked two kinds of question. One is permission: the agent asks before it runs a command, and
how often depends on the tool and its settings ([Approving commands](../coding-agents.md#approving-commands)).
The other is a choice that is yours: which Dataset, which model, which region, what to call a factor. In this
section the agent found two immune infiltrates. The prompt said "in the middle of the section", so it took the
larger one, which lies there. Without those words it would have had to ask.

Read what the agent says at its first steps. A wrong Dataset, model or region is quick to correct there, and
slow to correct once the Report is written.

## Reading the results

Open the Runbook folder and double-click `index.html`. Read in this order.

1. **The answer**, in the first paragraph of the front page.
2. **What was asked.** The prompt in a few lines, with a link to the full prompt, and the Dataset that was
   examined with its full address ("Dataset examined: **kidney-sc**, read from `s3://.../catalog.yaml`"). In
   your own Runbook, check that nothing you asked is missing and that the address is the Dataset you meant.
3. **The findings.** There should be one for each question of the prompt, and each verdict should have a number
   beside it. "Supported" above a finding means the agent checked it against a figure and a number from a table.
4. **The Report**, linked from the front page: every figure, with the evidence for each finding. Under each
   figure is the notebook that made it and the cell, for example `05-flows-dotplots.ipynb`, cell 6.
5. **A notebook**, when you want to see how a result was made. The front page gives a command for each one. Type
   it in a terminal, in the Runbook folder:

    ```bash
    cartoagent notebook open summary/notebooks/summary.ipynb
    ```

    JupyterLab opens in your web browser; to stop it, press Ctrl+C twice in the terminal. This command opens the
    Report notebook. Start there: its first cell lists the five steps and links to the notebook of each.

## Follow-up prompts

A follow-up asks about a result, changes something, or corrects the agent. The five below are on the front
page of the example, under "Things to ask the agent". Start each one with the name of the Runbook, "In the
Runbook compare-models-kidney, ...": you may have several Runbooks, and a session started today knows nothing
of yesterday's. The front page prints those words once.

**Asking about a result.** A question changes nothing in the Runbook.

> Why is t12-f48 ahead in the infiltrate?

> Which notebook made the infiltrate dot plot, and what does the size of a dot mean?

**Changing something.** Say what to change, and ask for the Report to be updated.

> Add CD4 to the T-cell genes of the infiltrate dot plot and update the Report.

The agent tells you which cell it will change, adds the gene there and shows you the new dot plot. When you
agree, it runs that notebook and the Report notebook, which reads from it, and writes the Report again. To check
afterwards:

> What is out of date?

**Correcting the agent.** Say what you think, and ask for the evidence. The Runbook names factor 27 a mix of
endothelial and mesangial genes. If you read it differently:

> Factor 27 looks like mesangial cells to me, not a mix. Check it against its genes and where it sits in the
> glomeruli.

The agent shows what the genes and the positions say, then changes the name or tells you why it does not.
Names of factors, clusters and regions stay marked as draft until you say that you approve them.
"Rename factor 27 to mesangial cells" would change the name without the check.

## When the agent goes wrong

- **A finding nobody asked for.** An earlier version of this Runbook reported that Xenium Ranger puts B cells
  into a tubule cluster. No question of the prompt asked for it, and it had not been checked the way the answers
  had. Say "Remove the finding about B cells; it is not part of my question", or "Keep it as an open question,
  not as a finding."
- **A finding without a number.** "t12-f48 resolves the infiltrate best" needs a score beside it. Say "Give the
  number behind this finding and the table it comes from."
- **Names taken from the Dataset.** If a figure still shows a stored name, say "Name these labels from their
  genes, as the prompt asked."
- **The wrong model, region or Dataset.** Say which one you meant: "Use the infiltrate in the middle of the
  section, not the smaller one." The agent runs again the steps that used it.
- **A figure you cannot read.** Say what is missing: "Put the factor number on every label."
- **"Not run" on the front page.** A note at the top says how many notebooks were never run (or do not hold the
  outputs of a run), "not run" or "outputs missing" stands beside each of them, and the findings read "Not
  confirmed" where you expect "Supported". The agent then made its results by typing commands and wrote the
  notebooks afterwards without running them, so nothing in the Runbook shows how a figure or number was made,
  and nobody can repeat it. When the note adds "Nothing reads what it makes, so nothing in the Report rests on
  it", the notebook is a side one and the findings stay as they are; it is still run or deleted before the
  Runbook is handed over. Say "Run every notebook, then export the Report again." If the agent answers that it cannot run notebooks, its tool is blocking it:
  [Using your coding agent](../coding-agents.md#can-notebooks-run-under-your-agent) says what to change, or
  type the command of the note yourself in a terminal and tell the agent to go on.
- **A figure that looks home-made.** cartoagent has a command for each usual figure (dot plot, crosstab, flow
  diagram, bar chart, map). If a dot plot has no size legend, or the Report's export or `cartoagent runbook
  check` said a figure "was drawn by the script ..., not by a cartoagent command", say "Draw this with the cartoagent command, not with your own code."
- **A command that fails for the agent but works in your terminal.** Codex and Antigravity run commands in a
  sandbox with the network turned off, and cartoagent reads the data over the network.
  [Using your coding agent](../coding-agents.md#tool-by-tool) says which setting to change.

## Keeping and sharing

A Runbook starts private: a personal one is a folder on your computer, a group one is in your copy of your
group's private repository. To make a finished Runbook public, ask the agent, or type
`cartoagent runbook promote <name>`. This copies it into the `runbooks/` folder of the checkout, and refuses when
it holds a Dataset that is only on your computer, a path on your computer or a file over 100 MB. It uploads
nothing: other people see the Runbook only after you commit and push the checkout yourself.
[Writing a runbook](writing-runbooks.md) and [Private and public work](../concepts/private-public.md) have the
details.
