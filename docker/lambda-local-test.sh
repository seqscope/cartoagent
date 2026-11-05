#!/usr/bin/env bash
# Invoke the image as a Lambda function locally, through the AWS Lambda Runtime Interface Emulator (RIE).
#   docker/lambda-local-test.sh [IMAGE]          (make lambda-test)
# The RIE binary is downloaded once into .cache/aws-lambda-rie/ (gitignored via cache rules) and mounted.
set -euo pipefail
IMAGE="${1:-cartoagent:dev}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARCH="$(uname -m)"; [[ "$ARCH" == "arm64" || "$ARCH" == "aarch64" ]] && RIE=aws-lambda-rie-arm64 || RIE=aws-lambda-rie
DIR="$ROOT/.cache/aws-lambda-rie"
mkdir -p "$DIR"
if [[ ! -x "$DIR/$RIE" ]]; then
  curl -fsSL -o "$DIR/$RIE" "https://github.com/aws/aws-lambda-runtime-interface-emulator/releases/latest/download/$RIE"
  chmod +x "$DIR/$RIE"
fi
NAME="cartoagent-lambda-test-$$"
docker run -d --rm --name "$NAME" -p 9000:8080 -v "$DIR:/aws-lambda" \
  --entrypoint "/aws-lambda/$RIE" "$IMAGE" /opt/venv/bin/python -m awslambdaric cartoagent.lambda_handler.handler >/dev/null
trap 'docker stop "$NAME" >/dev/null 2>&1 || true' EXIT
sleep 2
echo "[lambda-test] doctor:"
curl -fsS -XPOST "http://localhost:9000/2015-03-31/functions/function/invocations" \
  -d '{"command": "doctor", "args": ["--strict"]}'
echo
