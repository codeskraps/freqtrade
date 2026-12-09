#!/usr/bin/env bash
# Build the fork image locally: fork/build.sh [--amd64]
# --amd64 builds for the servers (linux/amd64); without it, for this Mac (arm64) to try it out.
# Tags: freqtrade-fork:<short sha> and freqtrade-fork:latest. The servers build their own (fork/deploy-sats.sh).
set -euo pipefail
cd "$(dirname "$0")/.."

base=$(git describe --tags --abbrev=0)
tag=$(sed -nE 's/^ARG FT_TAG=(.*)$/\1/p' fork/Dockerfile)
if [[ "$base" != "$tag" ]]; then
  echo "fork/Dockerfile FT_TAG=$tag but the branch is based on $base: update FT_TAG (and Dockerfile.test)" >&2
  exit 1
fi
rev=$(git rev-parse --short HEAD)
[[ -n "$(git status --porcelain -- freqtrade)" ]] && rev="${rev}-dirty"

platform=()
[[ "${1:-}" == "--amd64" ]] && platform=(--platform linux/amd64)
docker build ${platform[@]+"${platform[@]}"} -f fork/Dockerfile --build-arg FORK_REV="$rev" \
  -t "freqtrade-fork:${rev}" -t freqtrade-fork:latest .
docker run --rm ${platform[@]+"${platform[@]}"} --entrypoint cat "freqtrade-fork:${rev}" /freqtrade/FORK_REV
