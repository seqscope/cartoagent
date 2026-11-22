# Agent mode and API mode

Both modes build the same evidence and apply the same checks. They differ in who writes the answer (the Annotator)
and in whether anything leaves the machine. The decision is recorded in `docs/adr/0004-annotation-agent-first-api-optional.md`.

| | Agent mode (default) | API mode (opt-in) |
|---|---|---|
| Annotator | the agent of this session (you) | the Claude API, with the user's own key |
| When | always, unless the user asks otherwise | the user asks for an unattended run, a run in the Lambda (no agent there), or cartloader's exact request to compare with a cartloader run |
| Key | none | `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`) set by the user in the environment |
| Package | none | the optional extra `llm` (`pip install -e '.[llm]'`); the Docker image has it, without a key |
| Prompt | cartloader's text plus fenced cartoagent additions (family note, gene panel, ROI shares, cell context, neighbours, vetting, reference) and rules 14-16 | cartloader's text only; evidence with additions is refused unless `--allow-extensions`, and then the provenance says "not cartloader-exact" |
| Leaves the machine | nothing | the request, and only the request |
| Recorded annotator | your own name: pass `--annotator "<tool> agent"` (for example `"Codex agent"`). Without it: the value of `CARTOAGENT_AGENT` when set, else `Claude Code agent` in a Claude Code session, else `agent` | the model that answered |

## Agent mode

```bash
cartoagent annotate evidence <ds> -l <layer> ... -o <out>
# the agent reads <out>[.batchNN].prompt.md and writes <out>[.batchNN].annotations.json
cartoagent annotate apply <out>.annotations.json --names-out <names>
```

Candidate lists: `annotate candidates` without `--api` writes the prompt and schema; the agent writes the answer and
`--ingest RAW.json` checks and caches it. The verify pass: `annotate verify <out>`, the agent answers each prompt,
then `annotate verify <out> --merge`.

## API mode

Only when the user asked for it. Never ask for the key's value, never print it, never write it to a file. A missing
key or SDK exits 4 with the fix; tell the user what to set and stop.

```bash
cartoagent annotate run <ds> -l <layer> --api --names-out <names> -o <out>      # evidence --no-extensions, call, apply
```

or step by step:

```bash
cartoagent annotate evidence <ds> -l <layer> --no-extensions ... -o <out>
cartoagent --dry-run annotate call <out>.evidence.json                              # shows the batches, sends nothing
cartoagent annotate call <out>.evidence.json
cartoagent annotate apply <out>.annotations.json --annotator <model that answered> --names-out <names>
```

- **Model.** The default is claude-opus-5-5. claude-sonnet-5-5 (`--model-name claude-sonnet-5-5`) is the cheaper
  choice; offer it when the user asks about cost or runs many layers. claude-haiku-5-5 also works (no thinking
  parameter is sent for haiku, as cartloader does).
- **Request.** cartloader's exact request: a streamed message with its system and user text, the JSON schema and an
  explicit effort (`--effort`, default high), adaptive thinking except on haiku, the server-side refusal fallbacks
  (`--no-fallbacks` turns them off) and `--max-output-tokens` 128000. An answer that overflows the budget splits its
  batch in halves.
- **Responses** are saved as cartloader saves them, in `<out>.llm/`, and reused on the next run unless `--no-reuse`.
  They stay local and untracked (`*.llm/` is in the ignore list) beside the files they belong to; their sha256, the usage and the answering model go to
  `<out>.call.provenance.json`. `--report-only` rebuilds the annotations from the saved responses without calling
  the API.
- **Refusals** exit 5 with the stop details. Report them; do not retry with a reworded prompt.
- Candidate lists: `annotate candidates --api` (default effort low, as cartloader). Verify pass:
  `annotate verify <out> --annotator api` (responses in `<out>.llm/`, sha256 in the provenance).

## Either way

- The names are drafts. `--names-out` writes draft rows; only `names approve` on the user's word changes that.
- The HTML report and the review page are local files. Never upload them.
- Tests that call the API carry the `llm` marker and run only with `ANTHROPIC_API_KEY` and `CARTOAGENT_LLM_TESTS=1`.
