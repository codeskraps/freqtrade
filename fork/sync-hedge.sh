#!/usr/bin/env bash
# Put the hedge branch back on top of the fork: fork/sync-hedge.sh [<old codeskraps tip>]
#
# Branches: codeskraps (the fork: tag + fork commits) <- codeskraps-hedge (the fork + the hedge book commits).
# Every change to codeskraps (a new feature, a fixup, the monthly rebase onto a new upstream tag) is followed by
# this, so the hedge branch always carries the whole fork.
#
# <old codeskraps tip> is the fork commit the hedge branch sits on now. Default: where codeskraps-hedge meets
# origin/codeskraps, which is right as long as the rewritten codeskraps is not pushed yet (push both after this,
# with --force-with-lease). When codeskraps only got new commits on top, any default works.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -n "$(git status --porcelain)" ]]; then
  echo "Uncommitted changes: commit or stash first" >&2
  exit 1
fi
old=${1:-$(git merge-base codeskraps-hedge origin/codeskraps)}
echo "Rebasing the hedge commits ($(git rev-list --count "$old"..codeskraps-hedge)) from $(git rev-parse --short "$old") onto codeskraps ($(git rev-parse --short codeskraps))"
git rebase --onto codeskraps "$old" codeskraps-hedge
git log --oneline codeskraps..codeskraps-hedge
echo "Now: fork/test.sh on codeskraps-hedge, then git push --force-with-lease origin codeskraps codeskraps-hedge"
