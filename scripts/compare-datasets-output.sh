#!/bin/bash
# Stores what `cartoagent datasets ...` prints for a saved copy of the CartoStore index, so that two versions of the
# code can be compared. Run by hand, before and after a change to cartoagent/cartostore.py or the lite code under it:
#
#   scripts/compare-datasets-output.sh INDEX_DIR OUT_DIR     # INDEX_DIR holds datasets.parquet, collections.parquet
#   diff -r BEFORE_DIR AFTER_DIR                             # no output = the same, byte for byte
#
# Each command is run plain and with --json; stdout, stderr and the exit code go to OUT_DIR/<nn>.<plain|json>.*.
# The ids below are in the index of 2026-11-30; a command whose id has since left the index prints its error both
# times, which still compares. No network is used: the index is read from INDEX_DIR.
set -u
if [ $# -ne 2 ]; then
  echo "usage: $0 INDEX_DIR OUT_DIR" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")/.." && pwd)"
index="$(cd "$1" && pwd)"
out="$2"
mkdir -p "$out"
export CARTOAGENT_INDEX_URL="$index"
export CARTOAGENT_CACHE="$out/.cache"
ca="$here/.venv/bin/cartoagent"

multi=xenium-human-kidney-igan-healthy-multisample-20260913
n=0
run() {
  n=$((n + 1))
  local tag
  tag="$(printf '%02d' "$n")"
  printf '%s\n' "$*" > "$out/$tag.command.txt"
  "$ca" datasets "$@" > "$out/$tag.plain.out" 2> "$out/$tag.plain.err"
  echo $? > "$out/$tag.plain.exit"
  "$ca" --json datasets "$@" > "$out/$tag.json.out" 2> "$out/$tag.json.err"
  echo $? > "$out/$tag.json.exit"
}

run search kidney
run search --platform xenium --limit 0
run search --tissue brain --organism mouse --multisample
run search --no-multisample --disease igan
run search --collection mouse-brain-collection
run search --collection "Mouse Brain Collection Across Various Platforms"
run search --collection "Mouse Brain Collection Across Various Platforms (v0)"
run search "https://main.cartoscope.app/datasets?collections=xenium+public+dataset+collection+across+various+tissues&platform=Xenium-V1"
run search --limit 0
run search nothing-like-this-at-all
run search --collection no-such-collection-anywhere
run show xenium-human-kidney-igan-bull2024-20260516
run show "$multi-igan"
run show "$multi"
run show mouse-brain-collection
run show "https://main.cartoscope.app/dataset?uri=s3%2Fcartostore%2Fdata%2Fbatch%3D2026_09%2F$multi%2F$multi-igan"
run show "https://main.cartoscope.app/dataset?uri=s3%2Fcartostore%2Fdata%2Fbatch%3D2026_09%2F$multi"
run show "https://main.cartoscope.app/datasets?collections=lymphoid+organ+collection"
run show xenium-human-kidney-igan-bull2024-2026051
run show "https://main.cartoscope.app/dataset?uri=s3%2Fno-such-bucket%2Fnowhere"
run collections
run collections --multisample
run collections --no-multisample
rm -rf "$out/.cache"
echo "$n commands, plain and --json, written to $out"
