#!/usr/bin/env bash
# (Re)create the local dev venv in .venv: Python 3.14 like the official image, the bot's requirements
# (requirements.txt, hyperopt, plot) and the test/lint tools from requirements-dev.txt. No freqai, docs or
# pip-audit extras: fork/test.sh skips their tests.
set -euo pipefail
cd "$(dirname "$0")/.."
py=$(grep -m1 '^FROM python:' Dockerfile | sed -E 's/FROM python:([0-9]+\.[0-9]+).*/\1/')
uv venv --clear --python "${py:-3.14}" .venv
req=$(mktemp)
trap 'rm -f "$req"' EXIT
grep -E '^(ruff|mypy|pytest|time-machine|httpx2|types-|scipy-stubs)' requirements-dev.txt > "$req"
uv pip install --python .venv -r requirements.txt -r requirements-hyperopt.txt -r requirements-plot.txt -r "$req" -e .
.venv/bin/freqtrade --version
