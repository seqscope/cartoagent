# Factor annotation: the Claude Code agent by default, the Claude API only when asked

cartloader's `annotate_factors_with_llm.py` names every Factor of a model in one deep-reasoning request to an LLM
API. cartoagent runs inside Claude Code, where the agent can read the same prompt and write the same JSON answer
without an API key. Some users still want cartloader's exact request, to compare with cartloader runs, or in the
Lambda, where no agent runs. The user decided (2026-11-04) that both modes exist and that agent mode is the default.

## Agent mode (default, no key)

- `annotate evidence` writes cartloader's prompt (plus fenced cartoagent additions). The Claude Code agent writes
  `<out>[.batchNN].annotations.json`, and `annotate apply` checks it.
- `annotate candidates` without `--api` writes the candidate-label prompt and schema; the agent writes the answer and
  `--ingest` checks and caches it.

## API mode (opt-in)

- Commands: `annotate call OUT.evidence.json`, `annotate run ... --api`, `annotate candidates --api`.
- They send cartloader's exact Claude request: `messages.stream` with system and user text, `output_config`
  (effort and json_schema), adaptive thinking except on haiku, the server-side fallback beta, `max_tokens` 128000
  and an explicit effort; no temperature or thinking budget. The default model is claude-opus-5-5;
  claude-sonnet-5-5 is the cheaper choice.
- API mode sends cartloader's text only. Evidence built with cartoagent's additions is refused unless
  `--allow-extensions` is given, and then the provenance says "not cartloader-exact".
- Responses are saved as cartloader saves them (`<out>.llm/<batch>.<sha256[:16]>.json`, same key and payload). They
  stay local and untracked (the Runbook's `results/`); their sha256, the usage and the answering model are recorded in
  `<out>.call.provenance.json`. The answering model is the annotator that `annotate apply` records.
- The key is read by the Anthropic SDK from the environment (`ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`).
  cartoagent never asks for it, prints it or stores it. A missing key or SDK exits 4 with the fix; a refusal exits 5
  with its stop details. A run served entirely from cached answers needs neither. `--dry-run` sends nothing.
- The SDK is the optional extra `llm` (`pip install -e '.[llm]'`); the Docker image installs it, without a key.

- The verify pass (`annotate verify`) follows the same rule: the Claude Code agent is the Verifier by default;
  `--annotator api` is opt-in, needs `ANTHROPIC_API_KEY`, and saves its responses in `<out>.llm/` (local and
  untracked, sha256 in the provenance).

Names from either mode stay DRAFT until the user approves them.

## Consequences

In API mode the request is the only thing that leaves the machine, and only when the user asked for API mode. This
is the one exception to "Local outputs only" in `CLAUDE.md` and to the local-outputs rule of
[0001](0001-public-catalogs-only.md). Tests that call the API carry the `llm` marker and run only with
`ANTHROPIC_API_KEY` and `CARTOAGENT_LLM_TESTS=1`. Offline tests compare the request with cartloader's under a fake
SDK (`tests/fixtures/annotate/llm/requests.golden.json`).
