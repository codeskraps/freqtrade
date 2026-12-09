#!/usr/bin/env bash
# Run Freqtrade's test suite for the fork.
#   fork/test.sh                         whole suite in the local venv (.venv, fork/setup-venv.sh), ~1.5 min
#   fork/test.sh tests/freqtradebot -k pause   any pytest arguments
#   fork/test.sh --docker [pytest args]  same, inside the official image of the base tag (Dockerfile.test)
# Skipped everywhere: freqai (not installed), exchange_online (hits real exchanges), pip-audit.
set -euo pipefail
cd "$(dirname "$0")/.."

skip=(
  --ignore=tests/freqai
  --ignore=tests/exchange_online
  --ignore=tests/test_pip_audit.py
  --deselect tests/commands/test_commands.py::test_start_list_freqAI_models
  --deselect tests/rpc/test_rpc_apiserver.py::test_api_freqaimodels
)

if [[ "${1:-}" == "--docker" ]]; then
  shift
  tag=$(sed -nE 's/^ARG FT_TAG=(.*)$/\1/p' fork/Dockerfile.test)
  docker build -q -f fork/Dockerfile.test -t "freqtrade-fork-test:${tag}" . >/dev/null
  [[ $# -eq 0 ]] && set -- tests
  exec docker run --rm -v "$PWD:/freqtrade" -w /freqtrade "freqtrade-fork-test:${tag}" \
    python -m pytest -q -n auto -p no:cacheprovider "${skip[@]}" "$@"
fi

[[ -x .venv/bin/pytest ]] || { echo "No .venv: run fork/setup-venv.sh first" >&2; exit 1; }
export PATH="$PWD/.venv/bin:$PATH"   # some tests start the freqtrade command
[[ $# -eq 0 ]] && set -- tests
exec pytest -q -n auto -p no:cacheprovider "${skip[@]}" "$@"
