#!/usr/bin/env bash
# Build the fork image ON the sats droplet from the committed HEAD: fork/deploy-sats.sh
# Copies freqtrade/ and fork/ to ~/freqtrade-fork (replaced whole, so deleted files go too) and builds
# freqtrade-fork:<short sha> + freqtrade-fork:latest there. The build only copies the package over the
# official image, so it is quick and light on the 1 GB box.
# It does NOT restart the bot: the sats compose file lives in the bots repo (see docs in CLAUDE.md).
# Changes a remote host: ask before running it.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -n "$(git status --porcelain -- freqtrade fork)" ]]; then
  echo "Uncommitted changes in freqtrade/ or fork/: commit first (the server gets HEAD)" >&2
  exit 1
fi
rev=$(git rev-parse --short HEAD)
host=${SATS_HOST:-sats}

git archive HEAD freqtrade fork | ssh -o BatchMode=yes "$host" \
  'rm -rf ~/freqtrade-fork.new && mkdir ~/freqtrade-fork.new && tar -x -C ~/freqtrade-fork.new \
   && rm -rf ~/freqtrade-fork && mv ~/freqtrade-fork.new ~/freqtrade-fork'
ssh -o BatchMode=yes "$host" "cd ~/freqtrade-fork && docker build -q -f fork/Dockerfile \
  --build-arg FORK_REV=$rev -t freqtrade-fork:$rev -t freqtrade-fork:latest . \
  && docker image ls freqtrade-fork --format '{{.Tag}} {{.ID}} {{.CreatedSince}}'"
echo "Built freqtrade-fork:$rev on $host. Switch the bot in the bots repo (deploy/sats), not here."
