"""AWS Lambda entry point: run one `cartoagent` command and return its --json result.

Event (JSON):
    {"command": "doctor", "args": ["--offline"]}            # cartoagent doctor --offline
    {"argv": ["runbook", "list"]}                            # full argv instead of command + args
    {"command": "...", "args": [...], "threads": 4}          # optional --threads

Response: the command's --json payload (see cartoagent/cli.py), plus "log": the human-readable text and log
lines the command wrote (last 20,000 characters). Outputs are local files under /tmp (the only writable path in Lambda): pass `-o /tmp/...` in
the args; nothing is uploaded anywhere (docs/adr/0001). The working directory is /tmp/cartoagent-work.
This runs the CLI and the C++ tools only. An Anthropic API key is used only by `annotate call`, `annotate run --api`
and `annotate candidates --api` (and `annotate verify --annotator api` when it lands). The SDK reads ANTHROPIC_API_KEY
(or ANTHROPIC_AUTH_TOKEN) from the Lambda environment; cartoagent never reads, logs or stores it. The request goes to
the Claude API (docs/adr/0004); nothing else is uploaded. `fit lda`, `fit sbatch` and `tissue-domains` are not run in
the Lambda.
Lambda reads Catalogs only: the local FICTURE2 route (docs/adr/0010-local-ficture2-route.md) is off while a command
runs here (CARTOAGENT_LAMBDA=1, also implied by the AWS Lambda environment; cartoagent.fic.route_allowed).
"""

import contextlib
import io
import json
import os
import shlex

WORKDIR = "/tmp/cartoagent-work"


def _argv(event):
    if isinstance(event, str):
        event = json.loads(event)
    if not isinstance(event, dict):
        raise ValueError("event must be a JSON object")
    if "argv" in event:
        argv = event["argv"]
        argv = shlex.split(argv) if isinstance(argv, str) else list(argv)
    elif "command" in event:
        argv = shlex.split(event["command"]) + [str(a) for a in event.get("args", [])]
    else:
        raise ValueError('event needs "command" (+ "args") or "argv"')
    pre = ["--json"]
    if event.get("threads"):
        pre += ["--threads", str(int(event["threads"]))]
    return pre + [a for a in argv if a != "--json"]


def handler(event, context=None):
    from cartoagent import cli
    try:
        argv = _argv(event)
    except (ValueError, TypeError) as e:
        return {"ok": False, "exit_code": 2, "error": "UsageError", "message": str(e)}
    os.makedirs(WORKDIR, exist_ok=True)
    os.chdir(WORKDIR)
    out, err = io.StringIO(), io.StringIO()
    prev = os.environ.get("CARTOAGENT_LAMBDA")
    os.environ["CARTOAGENT_LAMBDA"] = "1"
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code, payload = cli.invoke(argv)
    finally:
        if prev is None:
            os.environ.pop("CARTOAGENT_LAMBDA", None)
        else:
            os.environ["CARTOAGENT_LAMBDA"] = prev
    payload = dict(payload)
    payload["argv"] = ["cartoagent"] + argv
    text = err.getvalue().strip()
    if text:
        payload["log"] = text[-20000:]
    return payload
