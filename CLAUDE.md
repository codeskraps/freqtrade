# CLAUDE.md: Freqtrade fork (codeskraps)

A fork of Freqtrade with the changes LadderFlip5k needs on Hyperliquid. **[FORK.md](FORK.md) is the plan and the
status**: what each feature is, why, and where in the code. Read it before starting a feature, and update it when a
feature lands or the plan changes.

The bots, strategies, configs and server compose files are **not here**: they are in the bots repo,
`~/Repos/freqtrade` (private, its own `CLAUDE.md`). FORK.md writes paths
there as `bots:<path>`. The strategy is `bots:user_data/strategies/ladder_flip.py`.

## Git

| Remote | URL | Use |
|---|---|---|
| `origin` | private git server | the fork; push here |
| `upstream` | `https://github.com/freqtrade/freqtrade.git` | fetch tags and releases only (push URL is `DISABLED`) |
| `github` | `https://github.com/codeskraps/freqtrade.git` (public GitHub fork) | the public copy of `codeskraps`, and the branches of upstream pull requests |

- Branch **`codeskraps`**, based on an upstream release **tag** (now `2026.12`), not on `develop`. It is a short stack
  of commits: the fork setup (FORK.md, this file, `fork/`), then **one commit per feature**.
- Branch **`codeskraps-hedge`** = `codeskraps` + the hedge book commits (FORK.md item 4). Fork changes go into
  `codeskraps` only, then `fork/sync-hedge.sh` rebases the hedge commits onto it. Each branch builds its own image
  (`freqtrade-fork`, `freqtrade-fork-hedge`; `fork/image.sh`). FORK.md, "Branches and images", has the rules and which
  bot runs which. Hedge build notes go in `HEDGE.md` (hedge branch only).
- Every feature sits behind a config setting whose default is stock Freqtrade behaviour, so the stock tests keep
  passing and a feature can be turned off on a server without a rebuild.
- Fixing a feature later: `git commit --fixup=<feature sha>`, then
  `GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash <base tag>` (no interactive editor here). After any rewrite of
  `codeskraps`, `fork/sync-hedge.sh`, then `git push --force-with-lease origin codeskraps codeskraps-hedge`. A fix
  to a hedge commit: the same on `codeskraps-hedge` with `--autosquash codeskraps`. Never force-push without `--with-lease`.
- `codeskraps` is public on GitHub since 2026-12-28 (`codeskraps-hedge` isn't). After a push to `origin`, push it there too,
  with the HTTPS command below and `codeskraps` as the branch. Nothing private goes in its files or commit messages:
  no server addresses, account figures or keys. Server steps belong in the bots repo.
- Commit identity is `dev@codeskraps.com`, set by the git config. No Claude attribution lines.
- Commit messages: `<area>: <what>`, e.g. `freqtradebot: graceful pause keeps adds running (graceful_pause)`.
- Upstream PRs: one local branch `pr/<name>` per change, cut from `upstream/develop`, upstream commit style
  (`fix: ...`, `feat: ...`), pushed to `github`. Push over HTTPS as `codeskraps`: `GH_TOKEN=$(gh auth token --user codeskraps) git -c credential.helper=
  -c 'credential.helper=!f(){ echo username=codeskraps; echo "password=$GH_TOKEN"; }; f' push github
  pr/<name>:<branch>`. PR descriptions are the user's own words (upstream rule), stating AI use.
- Before the first push of a `pr/*` branch to `github`, run `/freqtrade_pre_pr`; before pushing review fixes,
  `/freqtrade_pre_pr delta` (a personal skill, not in this repo). It runs upstream's CI steps and fresh reviewers, and
  helps with the description.
- Upstream, nothing is pushed or posted (branch, PR, description, comment, reply) before the user has reviewed the full diff
  and the exact text, and said yes to it. A later change needs a new yes.
- Items 1-3 of FORK.md may go upstream as pull requests, so write them in upstream's style (below) and keep each
  commit self-contained (code + tests + docs).

### Moving to a new Freqtrade release

```bash
git fetch upstream --tags
git rebase --onto <new tag> <old tag> codeskraps
# set FT_TAG to <new tag> in fork/Dockerfile and fork/Dockerfile.test (amend into the fork setup commit)
fork/setup-venv.sh && fork/test.sh && fork/test.sh --docker
fork/sync-hedge.sh   # the hedge commits onto the rebased fork (old base found from origin/codeskraps)
git checkout codeskraps-hedge && fork/test.sh && git checkout codeskraps
git push origin <new tag> && git push --force-with-lease origin codeskraps codeskraps-hedge
```

Re-check the line numbers FORK.md quotes, and every place a feature hooks into upstream code: a clean rebase does not
mean the hook still means the same thing. `fork/build.sh` refuses to build when `FT_TAG` and the base tag differ.

**Fork features merged upstream.** Before the rebase, check which of the fork's upstream PRs the new tag contains
(`git merge-base --is-ancestor <merge commit> <new tag>`; FORK.md lists the merge commit in each feature's section).
The merged version is the reviewed one and differs from the fork's commit, so don't let the rebase "resolve" it: drop
the fork's commit (and its FORK.md commit and fork-only tests) with
`GIT_SEQUENCE_EDITOR="sed -i '' '/^pick [0-9a-f]* <subject>/d'"` on the rebase, keep upstream's code, then go through
the differences FORK.md's section lists: anything in later fork commits or in the bots repo that relied on the fork's
version (names, signatures, behaviour) gets adapted, and the behaviour is re-checked on sats before the live bot. Then mark
the feature in FORK.md as "upstream since <tag>".

## Writing code here

- Upstream conventions: ruff (line length 100, config in `pyproject.toml`), mypy, type hints, pytest. Before a commit:
  `.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy freqtrade` and the tests.
- A new config setting goes in three places: `freqtrade/config_schema/config_schema.py` (type, default, description),
  the table in `docs/configuration.md` (or the doc page of its area), and the code that reads it with a default
  equal to today's behaviour (`config.get("graceful_pause", False)`).
- Tests go next to the ones the change touches (`tests/freqtradebot/`, `tests/optimize/`, `tests/persistence/`,
  `tests/strategy/`, `tests/rpc/` ...), with both the setting on and off. Fixtures are in `tests/conftest*.py`
  (`default_conf`, `default_conf_usdt`, `mock_trade_*`).
- Backtesting must behave like live for each feature (FORK.md says where: `freqtrade/optimize/backtesting.py`).
- Don't touch upstream files the fork doesn't need (no drive-by reformatting): every changed line is a possible
  rebase conflict each month.
- Fork-only files live in `fork/` and at the root only for `FORK.md` and this file.

## Dev environment

- Local venv `.venv` (git-ignored): Python 3.14 like the official image, the bot's requirements and the test/lint
  tools. Create or refresh with `fork/setup-venv.sh` (needs `uv`). No freqai, docs or pip-audit extras.
- Tests: `fork/test.sh` (whole suite, ~1.5 min, 8+ workers) or `fork/test.sh tests/freqtradebot -k pause`.
  `fork/test.sh --docker [args]` runs them inside the official image of the base tag (the deploy dependencies);
  run it before pushing a feature. Skipped in both: `tests/freqai`, `tests/exchange_online`, pip-audit.
  Baseline on 2026.12: 5162 passed, 20 skipped (hedge branch: 5203). `--docker` has its own baseline, failing on stock code too:
  `test_api_run`, `test_startup_time`, `test_create_userdata_dir_and_chown`, `tests/test_plotting.py` (the image has
  no plot packages), plus one API-server test that errors at random per run. Compare against `git stash` before
  blaming a change.
- Docker Desktop must be running for `--docker` and the image builds. If `docker info` fails, ask the user to start
  it.
- Image: `fork/build.sh` builds `<image>:<sha>` for this Mac (`freqtrade-fork` on `codeskraps`,
  `freqtrade-fork-hedge` on `codeskraps-hedge`); `fork/build.sh --amd64` for the servers.
  [fork/Dockerfile](fork/Dockerfile) is `FROM freqtradeorg/freqtrade:<tag>` with `freqtrade/` copied over the stock
  package (FreqUI stays, the dependencies stay the official ones).

## Debug and live testing

A dry-run bot is the test bed for the fork, and a live bot runs it too. The hosts, access, paths, checks and the
deploy and rollback steps are in the bots repo's server docs, not here.

**Rules.** Reading state is fine. **Ask before any change on a server**: deploying, restarting, editing configs,
touching the DB. Never print secrets into the chat. The live bot is live money: the fork goes there only after the dry
run, and only when the user says so.

Deploying a fork build: commit (and push), then `fork/deploy-sats.sh`, which copies `freqtrade/` + `fork/` of HEAD to
the server and builds the image there. It does not restart the bot. Back up the DB first (fork features may add columns
or tables), and check `/freqtrade/FORK_REV` in the container afterwards.

## Code map for the plan (Freqtrade 2026.12)

| Area | File |
|---|---|
| Main loop, entries, adds, order handling, pause | `freqtrade/freqtradebot.py` |
| Strategy interface, stoploss checks, callbacks | `freqtrade/strategy/interface.py`, `freqtrade/resolvers/strategy_resolver.py` |
| Trade and order model, migrations | `freqtrade/persistence/trade_model.py`, `freqtrade/persistence/migrations.py` |
| Minimum stake, precision, Hyperliquid | `freqtrade/exchange/exchange.py`, `freqtrade/exchange/hyperliquid.py` |
| Backtester | `freqtrade/optimize/backtesting.py` |
| Wallet | `freqtrade/wallets.py` |
| REST API / Telegram / webhooks | `freqtrade/rpc/` (`rpc.py`, `api_server/`, `telegram.py`, `webhook.py`) |
| Config schema | `freqtrade/config_schema/config_schema.py` |
