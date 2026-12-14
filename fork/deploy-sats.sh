#!/usr/bin/env bash
# Build the fork image ON the sats droplet from the committed HEAD: fork/deploy-sats.sh
# Copies freqtrade/ and fork/ to ~/<image> (replaced whole, so deleted files go too) and builds
# <image>:<short sha> + <image>:latest there; <image> follows the branch (fork/image.sh): freqtrade-fork on
# codeskraps, freqtrade-fork-hedge on codeskraps-hedge. SATS_HOST=<host> builds on another server. The build only copies the package over the
# official image, so it is quick and light on the 1 GB box.
# It does NOT restart the bot: the sats compose file lives in the bots repo (see docs in CLAUDE.md).
# Changes a remote host: ask before running it.
set -euo pipefail
cd "$(dirname "$0")/.."
source fork/image.sh
image=$(image_for_branch)

if [[ -n "$(git status --porcelain -- freqtrade fork)" ]]; then
  echo "Uncommitted changes in freqtrade/ or fork/: commit first (the server gets HEAD)" >&2
  exit 1
fi
rev=$(git rev-parse --short HEAD)
host=${SATS_HOST:-sats}

git archive HEAD freqtrade fork | ssh -o BatchMode=yes "$host" \
  "rm -rf ~/$image.new && mkdir ~/$image.new && tar -x -C ~/$image.new \
   && rm -rf ~/$image && mv ~/$image.new ~/$image"
ssh -o BatchMode=yes "$host" "cd ~/$image && docker build -q -f fork/Dockerfile \
  --build-arg FORK_REV=$rev -t $image:$rev -t $image:latest . \
  && docker image ls $image --format '{{.Tag}} {{.ID}} {{.CreatedSince}}'"
echo "Built $image:$rev on $host. Switch the bot in the bots repo (deploy/<bot>/docker-compose.yml), not here."
