# Writing the docs

The site is MkDocs Material. It is built locally (`make docs`, `make docs-serve`) and not deployed until the
repository is public.

## What is generated

`docs/hooks/generated_pages.py` builds these pages at build time. Edit their sources, never generated output:

| Page | Source |
|---|---|
| Concepts › Glossary | `CONTEXT.md` |
| CLI | the argparse definitions in `cartoagent/commands/*.py` (help strings are the docs) |
| Skills › one page each | `skills/<name>/SKILL.md` |
| Runbooks › the list | `runbooks/<name>/runbook.yaml` (title and summary of each) |
| Runbooks › one entry each | the Runbook's own pages, copied: `index.html`, `prompt.html`, `summary/results/report.html` and the result files they link |

New skills and runbooks appear in the navigation automatically. A new hand-written page under `docs/` must
be added to `nav` in `mkdocs.yml`; the strict build fails otherwise.

## Private runbooks

`make docs-private WORKSPACE=<folder>` (`CARTOAGENT_DOCS_PRIVATE=1` with `CARTOAGENT_WORKSPACE`) also renders that
Workspace's personal and group Runbooks, into `<folder>/site/` only. The hook moves any private build there even
when another `--site-dir` is given.

## Conventions

- Use the glossary's terms (Dataset, Multi-sample dataset, Sample, Collection, Catalog, Runbook, Promotion,
  Summary) and avoid the words it lists under *Avoid*.
- Link repo files as inline code (`skills/<name>/SKILL.md`): the hook turns paths of site pages into links.
- Write for GitHub and MkDocs at once. Two-space nested lists are fine, and placeholders like `<name>` show as
  text.
- `make docs` must pass with `--strict` before a commit.
