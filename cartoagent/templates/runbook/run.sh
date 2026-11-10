#!/usr/bin/env bash
# Reproduce this runbook ({{name}}): runs the steps of the README's Reproduce section, in the same order, and
# writes results/ next to this script (untracked).
# Copy the figures and tables the README shows into summary/ (tracked) when they change.
# Name Datasets by their Alias in runbook.yaml (-d ALIAS): an Alias with local: and public: uses the local Run
# directory when it exists on this machine and the public Catalog otherwise (with a warning).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="$HERE/results"
mkdir -p "$OUT"

# cartoagent doctor
# cartoagent ... -o "$OUT/..."
