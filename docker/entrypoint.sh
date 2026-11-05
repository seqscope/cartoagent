#!/usr/bin/env bash
# One image, two modes:
#  - AWS Lambda (AWS_LAMBDA_RUNTIME_API is set by the Lambda service or the runtime interface emulator):
#    start the runtime interface client with cartoagent.lambda_handler.handler.
#  - anything else: run `cartoagent "$@"` (e.g. `docker run --rm IMAGE doctor`).
set -euo pipefail
if [[ -n "${AWS_LAMBDA_RUNTIME_API:-}" ]]; then
  exec /opt/venv/bin/python -m awslambdaric cartoagent.lambda_handler.handler
fi
exec /opt/venv/bin/cartoagent "$@"
