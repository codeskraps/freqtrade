#!/usr/bin/env bash
# Image name per branch: codeskraps -> freqtrade-fork (bots without the hedge), codeskraps-hedge ->
# freqtrade-fork-hedge (the fork plus the hedge book). Any other branch: set FORK_IMAGE.
image_for_branch() {
  if [[ -n "${FORK_IMAGE:-}" ]]; then echo "$FORK_IMAGE"; return; fi
  case "$(git branch --show-current)" in
    codeskraps) echo freqtrade-fork ;;
    codeskraps-hedge) echo freqtrade-fork-hedge ;;
    *) echo "On branch '$(git branch --show-current)': set FORK_IMAGE (freqtrade-fork or freqtrade-fork-hedge)" >&2
       return 1 ;;
  esac
}
