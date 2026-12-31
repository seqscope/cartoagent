# Writing the docs

The site is MkDocs Material, published at [seqscope.github.io/cartoagent](https://seqscope.github.io/cartoagent/)
from the `gh-pages` branch. Build it locally with `make docs` (strict, into `site/`) or read it live with
`make docs-serve`; [Publish the site](#publish-the-site) says how a new version goes online.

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

## Publish the site

Publish only the public build, from a clean checkout of `main`:

1. Make sure `lite/` is at the commit the repository records: `git submodule update --init lite`. Without it the
   CLI, and so the CLI page, cannot be built.
2. Leave `CARTOAGENT_DOCS_PRIVATE` unset. A build made with `make docs-private` holds personal and group Runbooks:
   never publish it.
3. Run `make docs` and fix every warning, then search the built `site/` for paths of your own machine
   (`grep -rl "$HOME" site/`) and for names that are not public.
4. Run `make docs-deploy`. It refuses when `CARTOAGENT_DOCS_PRIVATE` is set or `lite/` is missing or not at the
   recorded commit, then runs `.venv/bin/python -m mkdocs gh-deploy --strict`, which builds the site again and
   pushes it to the `gh-pages` branch (this needs GitHub access). GitHub Pages serves that branch.

The CLI page prints the default of each option, except a default that is an absolute path inside the checkout or
your home folder: such a default names the machine the site was built on. In code, resolve such a path when the
command runs and give the option `default=None`, with the default said in its help text.

## Conventions

- Use the glossary's terms (Dataset, Multi-sample dataset, Sample, Collection, Catalog, Runbook, Promotion,
  Summary) and avoid the words it lists under *Avoid*.
- Link repo files as inline code (`skills/<name>/SKILL.md`): the hook turns paths of site pages into links.
- Write for GitHub and MkDocs at once. Two-space nested lists are fine, and placeholders like `<name>` show as
  text.
- `make docs` must pass with `--strict` before a commit.
