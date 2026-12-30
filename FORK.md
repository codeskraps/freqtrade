# Freqtrade fork plan

A fork of Freqtrade with the changes LadderFlip5k needs on Hyperliquid. Written 2026-12-07 from the Freqtrade
2026.11 source (the `freqtradeorg/freqtrade:2026.11` image) and the live bot's database. Line numbers below are in
Freqtrade 2026.11.

The bots, strategies and configs live in a separate repo, the bots repo
(private, local `~/Repos/freqtrade`). Paths written `bots:<path>` are in
that repo.

Status (2026-12-09): items 1, 2, 3a, 3b, can-short, backtest speed, isolated margin, 5a and 5b done. Since 2026-12-14
item 4 (the hedge) is built on its own branch, `codeskraps-hedge` ("Branches and images" below).
Branch `codeskraps` off tag `2026.11`, pushed to `origin`. Dev venv,
test runner, image build and the sats test-bed procedure are in `CLAUDE.md` and `fork/`. The **sats dry run runs the
fork image** (deploys in `bots:docs/SATS_SERVER.md`), and the live bot too since 2026-12-10
(the live bot's server doc). Left: 4 (the hedge), and
before 5b goes live, 5c (2026-12-10): Hyperliquid's rate limits and margin with many resting orders (A, B and
C done; D already covered by the strategy's 5% window).

## Branches and images: the fork and the hedge

Two branches, two images, decided 2026-12-14 (user's call): the hedge stays out of bots that don't need it.

| Branch | What | Image | Bots |
|---|---|---|---|
| `codeskraps` | tag + the fork commits (everything in this file except item 4) | `freqtrade-fork:<sha>` / `:latest` | sats and the live bot today; any bot without the hedge |
| `codeskraps-hedge` | `codeskraps` + the hedge book commits (item 4; status in `HEDGE.md` on that branch) | `freqtrade-fork-hedge:<sha>` / `:latest` | the live bot when the hedge goes live (H3); no dry run of the hedge (sats stays on `freqtrade-fork`) |

- **Fork changes go into `codeskraps` first**, never into the hedge branch. Then `fork/sync-hedge.sh` rebases the
  hedge commits onto the new `codeskraps` tip, so the hedge branch always has the whole fork.
- **Monthly upstream release:** rebase `codeskraps` onto the new tag (CLAUDE.md, "Moving to a new Freqtrade
  release"), then `fork/sync-hedge.sh` before pushing (it finds the old base from `origin/codeskraps`), test both
  branches, push both with `--force-with-lease`.
- **Images follow the branch:** `fork/build.sh` and `fork/deploy-sats.sh` read it (`fork/image.sh`): `codeskraps`
  builds `freqtrade-fork`, `codeskraps-hedge` builds `freqtrade-fork-hedge`. On a server they build in `~/<image>`.
- **Which bot runs which image** is set by the `image:` line of its compose file in the bots repo
  (`bots:deploy/<bot>/docker-compose.yml`), and written in its server doc (`bots:docs/SATS_SERVER.md`,
  the live bot's server doc). Moving a bot to the hedge image changes only that line; with `hedge.enabled` off it
  behaves as the fork.
- **Docs:** FORK.md and CLAUDE.md live on `codeskraps` (edit them there, then sync). Hedge build notes go in
  `HEDGE.md`, which only the hedge branch has, so the monthly rebase never conflicts on them.

## Summary

| Step | Item | Where | Effort |
|---|---|---|---|
| 1 | Graceful stop: adds keep running while paused, unfilled first entries are cancelled | Fork | Small, done |
| 2 | Trade time counts from the first fill | Fork | Small, done |
| 3 | No stoploss, and the minimum order rounded up to the size step | Fork | Small to medium |
| 4 | Hedge book: HYPE spot long + HYPE perp short, kept outside Freqtrade's trades | Fork + strategy | 1 to 1.5 weeks |
| 5 | Backtest: several ladder adds per candle | Fork | Small, done |
| 5 | Resting limit-order sets (entries, take-profits) | Fork | Large, done |
| 5 | Resting order sets: diff reconcile, one open-orders poll, API meter, margin window, small candle refresh, websocket margin | Fork + strategy | Medium, fork part done |
| - | Shorts follow `can_short` in the API and force entries | Fork | Small, done |
| - | Backtest speed: closed-trade profit as a running total | Fork | Small, done |
| - | Crypto and HIP-3 in one top-N pairlist | Config + research | Config |
| - | Add or remove margin of isolated positions | Fork | Medium, done |
| - | API memory leak: GC thresholds (upstream #13815, trade mode), `/historic_balance` reflection | Fork | Small, done |
| - | Orders not found by their id: look in the open orders | Fork | Small, done |
| - | Hyperliquid fills summed as decimals (a float sum left coins on the exchange) | Fork (upstream bug) | Small, done |
| - | A container stop finishes the running iteration (an order sent but not stored left a position) | Fork | Small, done |
| - | Balance: margin held by open orders, dry-run wallet history of unfilled trades | Fork | Small, done |
| - | Balance of unified / portfolio margin Hyperliquid accounts | Fork | Small, done |
| - | Dry run: limit orders fill on a price touch between checks | Fork | Small, done |
| - | Backtest: no exit at the open of a candle whose entry filled after it | Fork (upstream bug) | Small, done |
| - | Trade count shows more trades than wins + losses | FreqDroid | Small |
| - | Spot and perps in one bot | Dropped | - |
| - | Per-pair margin mode | Dropped (all isolated is fine) | - |

## How the fork is run

- Repo: `origin` (private git server), with a public copy of `codeskraps` on GitHub (codeskraps/freqtrade) since
  2026-12-28. Freqtrade itself is `upstream`. Branch `codeskraps` off the release tag.
- One commit per feature, each behind a config setting that defaults to normal Freqtrade behaviour. Each monthly
  release is then a rebase of a short list of commits onto the new tag.
- Image: `fork/Dockerfile`, `FROM freqtradeorg/freqtrade:<tag>` with the patched `freqtrade/` package copied
  over the stock one, so the dependencies stay the official ones. Built on the server itself (`fork/deploy-sats.sh`:
  only a copy layer), or `fork/build.sh --amd64` here.
- Deploy: `bots:deploy/sats/docker-compose.yml` runs `freqtrade-fork:latest` (since 2026-12-09);
  the live bot runs the fork since 2026-12-10, as `freqtrade-fork-hedge:latest` since 2026-12-14. Each feature goes to the sats
  dry run first, the live bot after, and the live bot only when the user says so.
- Tests: Freqtrade's own test suite: `fork/test.sh` in the local venv, `fork/test.sh --docker` in the official image
  plus the test tools of `requirements-dev.txt`. Each feature adds tests next to the ones it changes.
- Upstream: [fork/UPSTREAM.md](fork/UPSTREAM.md) lists what was offered as pull requests, what was merged and what is
  left. Every one accepted is a commit less to carry.

## 1. Graceful stop

Done (2026-12-09, commit `freqtradebot: graceful pause keeps adds running (graceful_pause)`;
deployed to sats 2026-12-09, the live bot 2026-12-10). Setting
`"graceful_pause": true`. While paused, `check_and_call_adjust_trade_position` lets adds through, and `process()` calls
`cancel_unfilled_entries()` after `manage_open_orders()` each loop: it cancels (reason `PAUSED`) the entry orders of
trades with no filled entry, so those trades are deleted. The `/pause` reply says so. Tests:
`tests/freqtradebot/test_graceful_pause.py`. Backtests have no pause, so nothing changes there.

Want: stop opening new positions, keep managing the open ones, adds and trims included.

Today `/stopentry` (also `/pause`, `/stopbuy`; Telegram and the REST API) puts the bot in `PAUSED`:

- New trades stop (`freqtradebot.py:358` enters only in `RUNNING`).
- **Adds are blocked**: `check_and_call_adjust_trade_position` returns before an add when paused
  (`freqtradebot.py:972`). Trims and exits go on.
- **Waiting first entries stay on the exchange and can still fill**: `manage_open_orders` runs in every state, so a
  resting first-entry limit can open a new position while paused.

Change, behind one setting (for example `graceful_pause: true`):

- Allow adds while paused.
- On pause, cancel the entry orders of trades with no fill yet (Freqtrade then deletes those trades, as it does for any
  fully cancelled first entry, `freqtradebot.py:2121`). A partly filled first entry is a position and stays.

`initial_state: "paused"` keeps the pause across restarts (the config schema allows `running`, `paused`, `stopped`).

## 2. Trade time from the first fill

Done (2026-12-09, commit `freqtradebot: trade open date from the first entry fill (open_date_from_fill)`), not
deployed. Setting `"open_date_from_fill": true`. On an entry fill, `LocalTrade.set_open_date_from_entry_fill()` sets
`open_date` to the earliest filled entry (`date_entry_fill_utc`): live in `_update_trade_after_fill`, in backtests in
`_try_close_open_order`. Readers checked: ROI (`interface.py` trade_dur), durations, RPC, reports move with it as
wanted; unfilled timeouts use the order's own date; funding fees use `date_last_filled_utc`; protections use
`close_date`. One reader needed a fix: `handle_onexchange_order` fetched exchange orders from `open_date`, now from the
first order. Known effects: a first entry filled in parts counts from its last fill once closed (the order's
`lastTradeTimestamp`); `--export signals` takes the candle before the fill. Open trades from before the deploy move on
their next entry fill. Tests: `tests/freqtradebot/test_open_date_from_fill.py`. LadderFlip keeps its `fill_ms`
custom data while the live bot runs stock Freqtrade; once both bots run the fork it can use `trade.open_date_utc`.

Want: a trade's age counts from its first fill, not from when its first limit order was placed.

Today `open_date` is set when the trade is created, at order placement (`freqtradebot.py:1214`, backtesting
`backtesting.py:1223`), and never moved. On the live bot the first fill came minutes to
hours after the order was placed. LadderFlip already works around it for its own time exit (it stores `fill_ms` in
the trade's custom data), but Freqtrade's ROI table, trade durations, `/status` and FreqUI count from placement.

Change: when a trade's first entry fills, set `open_date` to the fill time, live and in backtests. Check everything
that reads `open_date` (pair locks, protections, `ignore_buying_expired_candle_after`, reports). The placement time stays
in the orders table.

## 3. No stoploss, and the minimum order

Want: a strategy without a stoploss, where each trade decides whether it wants one.

Today `stoploss` is a required strategy setting (`resolvers/strategy_resolver.py:61`), so LadderFlip sets
`stoploss = -0.99` as a placeholder and uses `custom_stoploss` for shorts only. The placeholder almost never triggers
(the stop is divided by the leverage, so at 1x a long's stop sits at 1% of the entry price, and at higher leverage the
liquidation price comes first). What it costs:

- The minimum stake: Freqtrade adds a stoploss reserve of up to 1.5x (`exchange/exchange.py:1189`). This is why
  LadderFlip has `NO_STOPLOSS_RESERVE`, which patches `get_min_pair_stake_amount` at startup.
- FreqUI, `/status` and the reports show a -99% stop that is not real.
- A stop check against that level runs every loop and every backtest candle.

Change:

- Allow `stoploss = None`. `Trade.adjust_stop_loss` already accepts `None` (`persistence/trade_model.py:855`).
- Skip the stop check when a trade has no stop. `ft_stoploss_reached` compares `trade.stop_loss` directly
  (`strategy/interface.py:1635`); the liquidation check stays.
- `custom_stoploss` can still set a stop per trade.
- With no stoploss the minimum stake uses only the 5% amount reserve.
- Guard the other uses of the stoploss (about 18): minimum stakes on entry and cancel, stoploss re-initialisation at
  startup, the backtester, hyperopt, reports, RPC, the PrecisionFilter.
- Refuse `stoploss_on_exchange` without a stop; trailing stops ignore trades without one.

Also in this step, the other half of the minimum order: round the minimum amount up to the pair's size step so the
order is still worth $10 after rounding (today LadderFlip's `_exchange_min`, see `bots:CLAUDE.md`). After this step the
startup patch and `_exchange_min` can go.

**3a, minimum stake on the size step: done** (2026-12-09, commit `exchange: round the minimum stake up to the amount
step`). Setting `"min_stake_round_to_step": true`. `Exchange._get_stake_amount_limit` raises the minimum stake to the
value of the smallest amount on the step worth the usual minimum (cost limit x reserves), with a 1e-6 margin so
`stake / price` cannot truncate a step down. Every min-stake caller gets it, backtests too, and a repriced resting
entry is covered because its kept stake is re-validated at the new price. Tests in `tests/exchange/test_exchange.py`
(`*_round_to_step*`). With it on, LadderFlip's `_exchange_min` can go; its +10% buffer is then Freqtrade's 5%
`amount_reserve_percent`, at the order's own price. Deployed to sats 2026-12-09, the live bot 2026-12-10.
- **Reworked 2026-12-28** (commit `exchange: round the minimum stake for entries only (min_stake_round_to_step)`;
  deployed to sats and the live bot 2026-12-28), same setting, the version prepared for upstream (branch `pr/min-stake-rounding`, there
  without a setting; [fork/UPSTREAM.md](fork/UPSTREAM.md) item 7). Replaces the description above where they differ:
  - Only entries are rounded (`get_min_pair_stake_amount(..., for_entry=True)`: first entries, adds, resting and
    replaced orders). The checks on what is left of a position use the plain minimum: with the rounded one, a rest of
    exactly the smallest valid amount was a hair below it, so a partial exit or the cancel of a partly filled first
    entry could be refused (found in the code, not seen on a bot).
  - The exchange's own minimum is rounded up, not the minimum with the reserve, and the higher of that and the usual
    minimum counts. An entry at the minimum stake can now be worth 10.00 to 10.50 after rounding; before it was
    always at least 10.50.
  - Backtesting: a replaced order (`adjust_order_price`) is checked against the minimum at its new rate, not at the
    candle's open, and raised by at most 30%, as live.
  - A strategy that wraps `get_min_pair_stake_amount` has to pass `for_entry` on (`**kwargs`).
  - Hyperopt with the setting on crashed (`'NoneType' object has no attribute 'precisionMode'`): it removes the ccxt
    objects before its workers start. Found by the CI of #13871, fixed 2026-12-28 in the same commit (`Exchange` keeps
    the precision mode from startup). Not in the images deployed that day; live, dry run and plain backtests keep the
    ccxt objects, so they don't need it.
- Upstream: PR freqtrade/freqtrade#13871, merged 2026-12-29 (merge `c427952b8` on `develop`). At the first release that
  contains it, drop the fork's minimum stake commits and take `min_stake_round_to_step` out of the bots' configs.
- Different upstream: always on, no setting. The raised stake of a replaced backtest order goes through
  `validate_stake_amount()` again, so it is also checked against the free balance (the stake of an unfilled first entry is
  released first); the fork only has the 30% limit. `precisionMode` and `precision_mode_price` are attributes of `Exchange`, and
  `Backtesting.precision_mode` is gone: later fork commits that use it have to read `self.exchange.precisionMode`.

**3b, `stoploss = None`: done** (2026-12-09, commit `strategy: allow stoploss = None`). No config setting: the
strategy opts in by setting `stoploss = None`, every numeric stoploss behaves as before. A trade without a stop has
`stop_loss = 0` (`Trade.has_stop_loss` False), Freqtrade's existing "not set yet" state. Covered: stop checks (live and
backtest), `custom_stoploss` on stopless trades (shorts included), the stop re-applied after entry fills (it would have
put a stop at the entry price, since `stop_loss_pct` defaults to 0.0), the minimum stake, startup re-initialisation
(clears the old placeholder stops of open trades), `stoploss_on_exchange` refused, API / Telegram / reports. Tests in
`tests/strategy/test_stoploss_none.py`, docs in `docs/stoploss.md` ("No Stop Loss"). Deployed to sats
2026-12-09, the live bot 2026-12-10.

**LadderFlip after 3a + 3b** (bots repo, once the fork image with both runs on sats): `stoploss = None` instead of
-0.99, drop `NO_STOPLOSS_RESERVE` / `_drop_stoploss_reserve` and `_exchange_min`, set
`"min_stake_round_to_step": true` in the live/dry-run configs. Its `custom_stoploss` (shorts) keeps working. On the
first start, the open trades' -0.99 placeholder stops are cleared.

## 4. Hedge book

**Built on the `codeskraps-hedge` branch, not here** (see "Branches and images"); its build steps and status are in
`HEDGE.md` on that branch. The design below is the reference.


Want: the HYPE carry hedge (HYPE spot long plus an equal HYPE perp short) in the same bot as the ladder, so the bot
knows the hedge is open and handles its balance and stats, without mixing it into the ladder's stats.

The researched design is in the copytrade repo's LadderFlip paper bot
(`copytrade_ccxt/ladderflip/README.md`, research in `research/hedge.py`): 60% of equity, enter when 30-day funding is
at least 5% a year, exit below 0, rebalance at a 50% move, sell the hedge down from a 0.5 margin ratio to 0.35.

Design:

- Both HYPE legs stay **outside Freqtrade's trades**. W/L, `/profit` and the trade counts stay ladder-only with no
  filtering.
- The HYPE perp short is **cross margin**. Hyperliquid sets the margin mode per coin, and Freqtrade never trades HYPE
  (blacklisted), so the bot-wide `isolated` setting does not touch it. Cross lets the short draw on free USDC in a
  HYPE rally instead of being liquidated.
- Fork, a hedge book:
  - A table of hedge fills and funding payments, so the hedge survives restarts and keeps its history.
  - Wallet: ~~the ladder's budget leaves out the hedge's capital~~. **Changed 2026-12-14:** the ladder keeps
    sizing from the full equity (`available_capital` + closed ladder profit), which the pre-registered B30 + hedge
    test passed at 60% (`bots:docs/research/RESULTS.md`, "B30 ladder + HYPE hedge"); sized from more than the
    account, it failed. The hedge's capital only leaves the ladder's reports.
  - Reports: a `/hedge` endpoint; ladder, hedge and total in `/profit` and `/balance`; `hedge_fill` webhooks for
    FreqDroid.
  - Its own Hyperliquid connection for the spot and perp orders.
  - ~~Dry run: fills simulated at the mid with the research's costs.~~ **Dropped 2026-12-14** (user's call): sats
    stays on `freqtrade-fork`; in a dry run the hedge book only observes, and the hedge is tested on the live bot,
    observe mode first, then orders at a small cap.
- Strategy: the carry rule and the margin sell-down, ported from the copytrade repo's `engine/carry.py`.

**Portfolio margin: decided.** The live account has been on portfolio margin since 2026-12-14
(`userAbstraction` `portfolioMargin`). A small manual probe hedge (HYPE spot + an equal HYPE perp short) was
captured read-only before, during and after; findings and raw responses are in `bots:docs/research/hedge_probe/`
(FINDINGS.md). What it fixes for the hedge book:

- **Margin mode.** The short must be **cross, at HYPE's maximum leverage (10x)**:
  - Hyperliquid keeps a coin's last margin mode and leverage. HYPE still had isolated 1x from the ladder, and the
    first probe short opened isolated: portfolio margin ignored it and the spot backed nothing.
  - So the hedge's own connection sets cross 10x on HYPE before its first short. A mode change is refused on an open
    position.
  - Cross 10x has the same `portfolioMarginRatio`, maintenance and liquidation price as cross 1x (far away
    for the probe), and holds a tenth of the USDC (`spotHold`).
- **Balances.** Read from `spotClearinghouseState`, not from ccxt:
  - The spot HYPE's collateral value shows up as a negative USDT0 `hold` (HYPE x 0.65). ccxt maps it to a phantom
    `USDT` free balance.
  - At 10x the USDC `hold` turns negative, and ccxt's free USDC exceeds the total.
  - The ladder's USDC is USDC `total` - `spotHold` (the short's margin). HYPE and USDT stay out of Freqtrade's
    wallet and `/balance`.
- **Margin and ratio.** ccxt `fetch_positions` gives no `maintenanceMargin` and no `marginRatio` for cross. Read
  `crossMaintenanceMarginUsed` and `portfolioMarginRatio` from `/info`. Maintenance came out at 5% of the short's
  notional, as the research models.
- **Funding.** ccxt `fetch_funding_history` returns every coin's funding labelled with the requested symbol (VVV
  under HYPE). Use `userFunding` filtered on `delta.coin == "HYPE"`, or the position's `cumFunding.sinceOpen`.
- **Legs never match exactly.** The spot fee is paid in HYPE (a little less is received than bought), and spot sizes move in
  steps of 0.01. Compare the legs with a tolerance, not for equality.
- **Costs** match the research: spot 6.7 bps (paid in HYPE), perp 4.7 bps. Idle USDC and HYPE are supplied to the
  lending pool under portfolio margin, so they earn the supply rate.
- **Symbols:** spot `HYPE/USDC` is raw `@107` (token 150); the perp `HYPE/USDC:USDC` is raw `HYPE`.

**Auto-deleveraging (ADL): restore the short at once.** Hyperliquid closes profitable positions on the other side of
a liquidated account that went below zero. For the hedge that is a fast HYPE crash, with the short in profit.

How exposed the short is:
- **Ranking:** (mark / entry) x (notional / account value). A 60% hedge sits near 0.6 on the second term, against
  10-50 for leveraged traders, so it is near the end of the queue. The leverage setting does not enter.
- **Not documented:** whether a portfolio-margin account's whole value counts there.
- **What an ADL costs:** it closes the short at the previous mark price. The short's profit and the funding received
  stay. The cost is the spot left unhedged in a falling market until the short is back, plus re-entry fees (about
  5 bps + slippage).
- **The research did not model ADL.** Its hedge returns leave out this rare gap cost.

The hedge book:
1. **Watches the legs continuously.** Every bot loop (`hedge.watch_seconds`) it reads the short and checks that
   its `szi` still covers the spot HYPE within the tolerance. ~~Websockets (`userFills`, `userEvents`)~~: dropped
   2026-12-14, the bot loop owns the connection and runs every 5s, so a websocket would not restore sooner
   (HEDGE.md step 5).
2. **Treats a short smaller than wanted as ADL (or any outside close), unless the bot itself is trimming.**
   - It re-shorts at once: a marketable limit with a slippage cap, retried until the delta is back within tolerance.
   - The carry rule then decides separately whether to stay in. The ADL itself is not an exit signal.
3. **Records it:** a hedge-book row with the reason, and a `hedge_fill` webhook marked as an outside close.
4. **Detects by size, not by label.** How an ADL fill is labelled in the API (`dir`, the `liquidation` object, the
   ledger type) is not documented. Log the raw fill when one happens.
5. **Never adds spot to rebalance** when the short alone was cut. It restores the short, so the hedge's notional
   stays what the carry rule set.

Limits: no Freqtrade backtest of the hedge (Hyperliquid serves about 5000 candles; the HYPE research data cannot be
re-fetched, see the copytrade README).

## 5. Multiple limit orders per pair

Want: several resting limit orders on one trade at once (the ladder's adds resting at their levels).

Split in two (2026-12-09): the backtest gap is done (5a, below); resting order sets, live and backtest, are 5b.
Live already places the next add within one loop
(`process_throttle_secs` 5) of the previous fill: `process()` runs `manage_open_orders`, then
`process_open_trade_positions`.

### 5a. Backtest: several adjustments per candle (done)

Done (2026-12-09, commit `optimize: several position adjustments per backtest candle
(backtest_adjustments_per_candle)`). Setting `backtest_adjustments_per_candle` (default 1, stock): after an
adjustment entry fills within the candle, `adjust_trade_position` is called again, up to that many times
(`Backtesting._adjust_again_within_candle`, called from `_check_trade_exit`). The further adjustments run **after**
the candle's exit checks: the exit at the candle's open must not see fills from its low. A first version ran them
before the exit check and turned LadderFlip's 32% into 68%, nearly all from trades that filled a whole ladder on a
wick and exited at the same candle's open (PUMP 2026-08-22 05:10). Stock keeps that bias for its one adjustment
(fixed 2026-12-24, "Backtest: exits after an entry within the candle").
Only for strategies whose adds rest at their own levels; one that adds on every call would add N times at one price.
Tests in `tests/optimize/test_backtest_adjustments_per_candle.py`.

LadderFlip5k, `config_ladder_flip_5k_backtest.json`, 2025-01-01 to 2026-11-01, fee 0.045%, setting 1 vs 10:

| | 1 (stock) | 10 |
|---|---|---|
| Trades | 6460 | 6515 |
| Total profit | 31.98% | 40.48% |
| Profit factor | 4.15 | 5.45 |
| Drawdown (equity) | 1.06% | 0.66% |
| Drawdown (wallet balance) | 7.33% | 7.43% |
| Trades with 10 entries | 19 | 32 |

The gain is from crash candles where every level fills (AAVE 2026-08-22 05:10: 10 entries in the candle, exit
two candles later, +$45.9 against +$0.7). Live places one add per loop, so in a fast wick it gets fewer: setting 1 is
the lower bound and 10 the upper bound (what resting all adds at once, the live part of 5, would get). Runs take
about 50-60 min each with the fork venv.

### 5b. Resting limit-order sets (done)

Entry sets done (2026-12-09, commit `strategy: resting entry order sets (resting_entry_orders)`): the shared parts are
in `freqtrade/strategy/resting_orders.py` (`LimitOrder`, `RestingOrderTracker`: when each trade was last reconciled,
what each order was requested as, which orders could not be placed); live in `freqtradebot.py`
(`_execute_entry_signal`, `process_resting_entry_orders`, entry mode `"resting"`); backtest in `backtesting.py`
(`_enter_resting_orders`, `_resting_entries_for_candle`). Docs: `strategy-callbacks.md#resting-entry-orders`. Tests:
`tests/freqtradebot/test_resting_entry_orders.py`, `tests/optimize/test_backtest_resting_entry_orders.py` (with the
docs example). Not on sats: no strategy uses it yet. Choices made while building it: `custom_price_max_distance_ratio`
does not limit resting orders (a ladder rests far from the price); `confirm_trade_entry` runs for the order that
creates the trade only; a market add from `adjust_trade_position` still cancels the set (stock), and the next
reconcile places it again.

Exit sets done (2026-12-09, commit `strategy: resting exit order sets (resting_exit_orders)`). Same tracker, now per
side; live `process_resting_orders` (was `process_resting_entry_orders`) reconciles exits, then entries; backtest
`_resting_orders_for_candle` (was `_resting_entries_for_candle`). Docs: `strategy-callbacks.md#resting-exit-orders`
(with an example tested in `tests/optimize/test_backtest_resting_exit_orders.py`). Tests:
`tests/freqtradebot/test_resting_exit_orders.py`, `tests/optimize/test_backtest_resting_exit_orders.py`. Changes
from the design below, found while building it:

- **A new column after all**: `Order.ft_resting` (migration on the orders table). Without it, after a restart a
  resting take-profit cannot be told from a stock exit order, and a stock exit order must stop the reconcile (the
  trade is exiting). Entry orders of a set are marked too. Replaced or timed-out resting orders are left out of
  `canceled_exit_order_count`, which is how they do not count toward `exit_timeout_count`.
- `execute_trade_exit(resting=True)` skips `handle_similar_open_order` (it would cancel the other take-profits),
  `cancel_stoploss_on_exchange` (the stoploss stays while take-profits rest), `custom_exit_price` and the
  `_exit_reason_cache`. `confirm_trade_exit` is already skipped for partial exits.
- `trade.exit_reason` is set from the filled order's tag (each placement sets it, so it held the last placed one).
- When a fill closes the trade, `_update_trade_after_fill` cancels its other open resting orders directly
  (`cancel_order_with_result`, reason `"cancelled, trade closed"`), not through `handle_cancel_enter`, which would
  recalculate the closed trade. A fill of such an order between the close and the cancel is only logged.
- The backtester keys "new candle" on the main candle (`timeframe_to_prev_date`), so with `--timeframe-detail` it
  does not reconcile on every detail candle (the entry sets did); a fill still makes the next detail candle
  reconcile. A take-profit below the candle's low (above the high for shorts) fills at the low (high), as
  `custom_exit_price` does. A strategy with stock entries keeps the stock order (entry fill, then exit check).
- Take-profits the exchange would refuse are left out by one check shared by live and backtesting
  (`split_refused_exits`): amount 0 after precision, stake below the pair's minimum
  (`get_min_pair_stake_amount(pair, price, 0.0, leverage)`), or a position left below the minimum once it and the
  take-profits closer to the price fill (stock's partial-exit rule). Stock itself only checks the remaining position
  for partial exits, so a too-small partial exit fills in its backtests and is refused live.

Want: several limit orders resting on one trade at once, entries (a ladder of adds, several first-entry prices) and
exits (a take-profit ladder). Written for upstream, not for LadderFlip: LadderFlip moves to it later.

Today:

- The trade model already keeps a list of orders (`Trade.open_orders`, `has_open_orders`), and
  `manage_open_orders` checks every open order for timeouts and price changes. Freqtrade marks this as planned:
  `# TODO Remove to allow mul open orders` (`freqtradebot.py:940`).
- **A new order cancels the others**: `execute_entry` and the exit path call `handle_similar_open_order`
  (`freqtradebot.py:2104`), which cancels all open entry and exit orders when the new one differs.
- `adjust_trade_position` returns one `(stake, tag)`; `adjust_entry_price` returns one price for one order.
- The backtester fills only the latest open entry order per candle (`backtest_loop`, step 3,
  `select_order(entry_side, is_open=True)`), and assumes one open exit order.
- Already fine with several open orders: `handle_cancel_enter` deletes a trade only when no other order is open and
  nothing filled; the dry-run wallet reserves the stake of every open entry order (`wallets._update_dry`).

Design (agreed 2026-12-09), "all or nothing" per side:

- **API.** Two opt-in strategy callbacks returning `list[LimitOrder] | None`; `LimitOrder(price, stake=None,
  amount=None, tag=None)` is a small dataclass exported from `freqtrade.strategy` (entries are sized by `stake`,
  exits by `amount` in base currency, read from `trade.amount`).
  - `resting_entry_orders(pair, trade, current_time, proposed_rate, proposed_stake, side, entry_tag, **kwargs)`:
    every entry limit order that should rest. With `trade=None` (on an entry signal) it gives the opening set, in
    place of `custom_entry_price` / `custom_stake_amount`; with a trade, the set for it (unfilled first-entry
    orders, then adds).
  - `resting_exit_orders(trade, current_time, current_rate, current_profit, **kwargs)`: the take-profit orders
    (reduce-only on futures), only once the trade has a position.
  - `None`: keep what rests (with `trade=None`: stock, one order). `[]`: nothing rests on that side.
- **Owner.** A strategy that implements a callback owns that side's orders for all its trades: `adjust_entry_price`
  / `adjust_exit_price` do not apply to them (the set is the price authority), nor `max_entry_position_adjustment`.
  No new column. Entry sets with more than one order need `position_adjustment_enable` (the extra orders are adds);
  without it only the first order is used.
- **Reconcile**, per trade and per side: desired orders vs open orders by price and amount after exchange precision
  (a partly filled order by its original amount). Equal: nothing. Different: cancel all of that side
  (`replacing=True`, so an unfilled trade is not deleted) and place the set (since 5c A: only the orders that
  differ). When: on trade creation, on each new
  candle, and right after any fill of the trade. Each order still goes through the stake limits, the free wallet and
  price precision; one that fails is left out with a log line. A fill or rejection mid-way is fixed by the next
  reconcile. If none of an unfilled trade's orders could be placed, the trade is deleted (`replace_order_failed`).
- **Timeouts** stay: `unfilledtimeout`, `check_entry_timeout` and `check_exit_timeout` apply to these orders as to
  any; the next reconcile places a timed-out order again (the whole side, all or nothing). An unfilled set times out
  together and its trade is deleted, as stock does with one order. Exception: take-profit orders do not count toward
  `exit_timeout_count` (a resting take-profit has not failed; counting it would force-exit at market).
- **Other exits** (stoploss, ROI, exit signal, `custom_exit`, liquidation) cancel all open orders and exit, as stock.
  A take-profit set capped at the open amount; when the last one fills, the remaining entries are cancelled.
- **Backtester**: placement and reconcile at the same moments as live. Within a candle: (1) the exit check at the
  open, with the trade as it was before this candle (the 5a lesson); (2) take-profits the range reaches, with the
  position at the open; (3) entries the range reaches, highest first for a long; the new state counts from the next
  candle.
- **Commits**: (1) `strategy: resting entry order sets (resting_entry_orders)`, live and backtest; (2) exits on the
  same mechanism. Each with docs (`strategy-callbacks.md`, `backtesting.md`) and tests with the callback absent and
  present.
- **Not in these commits**: Hyperliquid load (one `fetch_order` per open order per loop, 6 ladders x 9 adds = 54
  calls; planned in 5c with the diff reconcile and margin), FreqUI and FreqDroid display of several open
  orders (check only that `/status` and Telegram do not break), LadderFlip.
- Resting orders reserve margin on the exchange from placement, not from fill.

Upstream: the old issues freqtrade/freqtrade#3702 and freqtrade/freqtrade#1519 asked for several trades per pair,
which the maintainer declined. Several orders on one trade is a different request. Open an issue with this API
before a pull request.

Cheaper for the backtest gap alone was `--timeframe-detail 1m` (adds every minute, at a large memory cost: a full
2020-2026 run already peaks around 7 GB); 5a replaces it.

### 5c. Resting order sets on Hyperliquid: API load and margin (fork part done)

Planned 2026-12-10, before any strategy uses 5b live. 5b as built is too costly for many pairs with many resting
orders: one changed order replaces the whole side, and every open order is polled on its own each loop.

Hyperliquid's limits (docs, "Rate limits and user limits", read 2026-12-10):

- **Per IP**: 1200 weight a minute. An exchange action (place, cancel, modify) weighs `1 + floor(n / 40)` for n
  orders in it; `orderStatus` (ccxt `fetch_order`) 2; `openOrders` / `frontendOpenOrders` 20 (per perp dex: HIP-3
  dexes are separate calls, `dex` param); `clearinghouseState`, `l2Book`, `allMids` 2.
- **Per address**: 10,000 requests to start, plus 1 per USDC traded since the account was created. A batch of n orders
  counts as **n**: batching saves nothing here. Cancels have their own allowance, `min(limit + 100000, limit * 2)`.
  Over the limit: 1 request every 10 s. More can be bought with `reserveRequestWeight`, 0.0005 USDC a request
  (100,000 for $50). Info requests do not count. Check an address with
  `{"type": "userRateLimit", "user": <address>}` on `/info` (`cumVlm`, `nRequestsUsed`, `nRequestsCap`).
- **Open orders**: 1000 per account (+1 per 5M USDC volume, at most 5000); above 1000, reduce-only and trigger
  orders are refused.
- ccxt 4.5 has `create_orders` (several pairs in one action), `cancel_orders` (one pair),
  `cancel_orders_for_symbols` (several pairs), `edit_orders` (`batchModify`) and `fetch_open_orders` for Hyperliquid.
  Not in the docs: whether a modify keeps the oid and the queue place, and a maximum batch size. Nothing below
  depends on either.

What 5b costs (sats-like setup: 20 pairs, a ladder of 10 entries and a take-profit):

- **All or nothing** (`_reconcile_resting_entries` / `_reconcile_resting_exits`): any difference cancels the whole
  side. Each open order takes a `fetch_order`, a cancel and a second `fetch_order` (Hyperliquid's cancel reply has no
  fill, so `cancel_order_with_result` fetches again), then every desired order is placed: about 30 calls in a row
  and 10 placements off the address budget, for one changed level. It happens on any added, dropped or moved
  level; on every take-profit after every entry fill (its amount follows the position); and on every level of every
  ladder whenever stakes follow the wallet (DYNAMIC_SLOTS: budget = (capital + closed profit) / slots), that is
  after each closed trade.
- **Polling** (`manage_open_orders`): one `fetch_order` (weight 2) per open order per loop. 110 open orders is 220
  weight a loop, 2640 a minute at `process_throttle_secs` 5, twice the IP limit; ccxt's rate limiter then stretches
  every loop and the candle and balance calls wait behind it.
- **Margin**: resting entries hold margin from placement (seen on the live bot: the free balance drops). Full ladders on 20
  pairs at a $1,000 budget need about $20k on a $10k wallet.
- **Dry runs hide all of it**: dry-run orders are local (`fetch_dry_run_order`), with no exchange calls, so sats
  shows neither the load nor the margin; the live bot would be the first to.

Plan:

- **A. Diff reconcile: done** (2026-12-10, a fixup of the exit commit `strategy: resting exit order sets`, which
  holds the shared mechanism; no setting: resting sets are opt-in by callback). `RestingOrderTracker.diff` (was
  `same`) matches open and desired orders per side by key (price and amount after precision, an order by what it
  was requested as) and returns the open orders to cancel and the desired orders to place, or None when nothing is
  to do (the missing ones are the ones refused last time). Live and backtest cancel only those, then place only the
  missing ones; entries closest to the price first (`nearest_entries_first`: when the balance runs out, the far
  ones are left out). Kept orders keep their tag and order date. If a cancel is refused or anything of the trade
  filled while cancelling (`FreqtradeBot._cancelled`, `filled_amount`), nothing is placed and the trade stays due
  for the next loop (before, a cancel that filled part of an order placed the set computed before the fill). Exits
  run `split_refused_exits` on the whole set and place only its missing orders. Tests: the
  `test_changed_set_replaces_only_the_difference` / `..._the_changed_take_profits` tests (live and backtest),
  `test_fill_while_cancelling_retries_next_loop`. Docs: `strategy-callbacks.md` (resting entry and exit orders).
- **B. One open-orders poll a loop: done** (2026-12-10, commit `exchange: poll the open orders of all pairs once
  per loop (poll_open_orders)`). Setting `exchange.poll_open_orders` (default false: one `fetch_order` per open
  order, as stock). On, `manage_open_orders` starts with `Exchange.fetch_open_orders_all()` (`fetchOpenOrders`
  without a symbol; Hyperliquid one call per perp dex, `_fetch_open_orders_params`: the main dex with spot, then
  each of `hip3_dexes`) and `FreqtradeBot._unchanged_open_order` hands an order in it that is still open with the
  filled amount the bot has to the stock code in place of the `fetch_order` dict; an order missing from it (filled,
  cancelled, placed after it) or with a new fill is fetched on its own. The resting reconcile uses the same snapshot
  before each cancel. A failed snapshot falls back to fetching each order for that loop. Exchanges opt in with
  `_ft_has["fetch_open_orders_all"]` (only Hyperliquid); the setting on another exchange is refused at startup
  (`validate_poll_open_orders`). Dry run: the snapshot is the open dry-run orders, each checked for a fill as
  `fetch_order` does, so sats runs the same path with no exchange calls. Upstream hooks: two lines in
  `manage_open_orders`, one `_ft_has` key. Tests: `tests/exchange/test_fetch_open_orders_all.py`,
  `tests/freqtradebot/test_poll_open_orders.py` (setting on and off). Docs: `configuration.md` (exchange table),
  `strategy-callbacks.md` (exchange limits note). 110 open orders: from 220 weight a loop to 20 plus 2 per changed
  order. Not on sats yet (no strategy there rests many orders).
- **C. API meter: done** (2026-12-11, commit `exchange: log the API rate-limit use per minute
  (api_meter)`). Setting `exchange.api_meter` (default false). On, `freqtrade/exchange/api_meter.py`'s `ApiMeter`
  wraps `sign()` of both ccxt instances (ccxt signs each request it sends, retries included, sync and async) and
  prices each request with `Exchange._api_request_cost(path, params)`; in dry-run, the order calls that stay local
  (`create_order`, `create_stoploss`, `fetch_order`, `cancel_order`, `fetch_open_orders_all`) are priced by
  `_dry_run_request_costs`. Once a minute it logs `API meter Hyperliquid HH:MM UTC: IP weight W of 1200, address
  requests R, cancels C (since start: ...). Weight by request: ...`. Hyperliquid's costs: info 20, the light ones 2
  (`l2Book`, `allMids`, `clearinghouseState`, `orderStatus`, `spotClearinghouseState`, `exchangeStatus`), `userRole`
  60; an action `1 + n // 40` weight and n address requests (cancels on their own count); dry-run entries also
  count the `updateLeverage` that `_lev_prep` sends live before every entry order (so each live entry order is 2
  address requests), and a dry cancel the `orderStatus` that follows a live Hyperliquid cancel. Not counted: the
  websocket. The extra weight of `candleSnapshot` (per 60 candles, at most 5,000) and `fundingHistory` (per 20
  rates, at most 500) is estimated from the time range asked, one more weight per block (the docs do not say how
  much; added 2026-12-11 after E).
  Exchanges opt in with `_ft_has["api_meter"]` (only Hyperliquid); refused elsewhere at startup
  (`validate_api_meter`). Upstream hooks: one line in `__init__`, one per dry-run branch. Tests:
  `tests/exchange/test_api_meter.py`. Docs: `configuration.md` (exchange table), `strategy-callbacks.md`.
- **D. Margin window: already in the strategy, no new code** (checked 2026-12-11). LadderFlip5kD2 (and B30, its
  subclass) rests only the ladder orders within `REST_WINDOW` (5%) below the current price (since 2026-12-09), sizes
  the adds from the first fill's actual value (`_first_value`, not the wallet) at the levels stored at the first fill
  (`custom_data["levels"]`), and keeps a waiting first entry's set where it rests until the band moves
  `REPRICE_MIN` (0.2%; `_rest_lay`, 2026-12-10). The "$20k on a $10k wallet" above assumed whole ladders resting, which
  never happens. Measured 2026-12-11 08:20 UTC: sats (20 pairs, 1x, $10k) 1-5 resting orders a ladder, $2,562 of
  entry margin resting (about $950 of it the waiting ladders' first entries and adds) plus $943 in positions, about
  35% of the wallet; the live bot a similar share. Freqtrade's balance `total`
  leaves out the margin held by resting orders, which is why
  `available_capital` is set on both. In a broad crash the filled ladders reach the wallet first and their deepest
  adds are refused (accepted 2026-12-02); the tracker keeps a refused order from being retried each loop. Found on
  the way: the fork logs a trade whose resting set the strategy emptied before any fill ("1 open, 0 wanted") as a
  WARNING "Could not place the resting entry orders ..., removing it"; nothing failed there (sats: STRK, ZEC, XYZ).
  Fixed (2026-12-11, in the resting exit orders commit): an emptied set before any fill drops the trade like a
  cancelled entry ("Buy order fully cancelled. Removing Trade"); the warning stays for orders that could not be placed.
- **E. Small candle refresh: done** (2026-12-11, commit `exchange: refresh cached candles with the missing ones
  only (ohlcv_partial_refresh)`). Found with C: on each new candle Freqtrade refreshes a cached pair with one call
  asking for the exchange's full candle limit, 5,000 on Hyperliquid (2,280 for 1d, the whole history), and
  `candleSnapshot` costs 20 + 1 per 60 candles returned, about 103. The live bot's ~25 pairs at each 5-minute boundary came
  to ~2,600 weight in that minute against 1,200: 246 of 339 429 lines (09:00-12:59 UTC) fell in that minute. Setting
  `exchange.ohlcv_partial_refresh` (default false). On, `_build_coroutine` passes a `limit` of the candles since
  the last cached one plus the forming one plus 1 (`_partial_refresh_limit`, capped at the candle limit) to
  `_async_get_candle_history` (new `limit` argument) when the cache can be used; `_process_ohlcv_df` merges them as
  before, so the dataframes are the full refresh's (tested candle by candle). On Hyperliquid a refresh returns
  about 5 candles (weight 20). Unchanged: the first download, the eviction after a gap longer than the limit,
  `cache=False` calls (pairlists), the `since_ms` calls (funding fees). Needs an exchange that answers a `limit`
  without `since` with the newest candles. Upstream hooks: a few lines in `__init__`, `_build_coroutine` and
  `_async_get_candle_history`. Tests: `tests/exchange/test_ohlcv_partial_refresh.py`. Docs: `configuration.md`.
  Measured 2026-12-30: refreshing 25 cached pairs in full got no 429s with ccxt's defaults, but the first download at
  startup does, on stock too, and this setting does not change that one ([fork/UPSTREAM.md](fork/UPSTREAM.md) item 8).
  Deployed 2026-12-11 (fork `5b13b6f58`, setting on): sats 12:45 UTC, the live bot 13:18 UTC. 429s only in the startup
  scan since (the live bot: none in 20 minutes over four refreshes, 45-106 an hour before); the meter's busiest minute 604
  (the live bot) and 802 (sats, 5m + 1h refresh), against ~2,600 before.
  The "about 103" a request and "~2,600 against 1,200" above are estimates (one weight per 60 candles), and too high: on
  2026-12-30 refusals began at about 155,000 candles in a clock minute, which this formula counts as some 3,200. So the
  meter's candle weight compares minutes, it does not tell when 429s start. The setting is still needed: when the websocket
  fails, all pairs refresh over REST at once, and 30 full requests are right at that limit.
- **F. Websocket margin: done** (2026-12-30, commit `exchange: margin before an unrequested pair leaves the websocket
  (ws_ohlcv_expiry_margin)`). Freqtrade drops a pair from the websocket when its candles were not requested for the
  timeframe + 20 s. They are requested once per candle, by the loop, so a loop that starts more than 20 s later in its candle
  than the one before drops all pairs at once, and their refresh goes to REST. Setting
  `exchange.ws_ohlcv_expiry_margin` (seconds, default 20 as in stock). A pair kept longer cannot give old candles:
  `_try_build_from_websocket` still wants the previous candle and an update within the last half candle. Tests in
  `tests/exchange/test_exchange_ws.py` and `test_exchange.py`. Docs: `configuration.md`.
  Sats, 30 pairs, 2026-12-30: 226 fallbacks and 197 removals an hour before; with 300 s, 18 and 0 over 30 minutes, in which
  one gap between two loops (326 s) was over the stock limit. The rest are US stocks whose last websocket update was too old.
- **Later, only if C shows a need: true batching.** One `create_orders` and one `cancel_orders_for_symbols` a loop
  for all pairs. Saves IP weight and round trips in bursts (startup, a new ladder, a pause cancelling everything),
  not address budget. Needs `execute_entry` / `execute_trade_exit` split into prepare, send and apply: large
  upstream functions, a rebase cost every month.

Deployed 2026-12-10/11 (fork `b28cf8230`, A, B and C, with `poll_open_orders` and `api_meter` on): sats dry run
23:24 UTC, the live bot 07:58 UTC. Sats over 8.5 hours: IP weight 327 a minute on average after startup, at most 1000;
about 2,800 address requests and 1,200 cancels a day (20 pairs, LadderFlip5kB30); its `l2Book` weight is mostly the
dry-run fill check. The live bot after the switch: 210-230 weight a minute (no `orderStatus` polling), 429s only at startup
(20-30 every 10 minutes before), heartbeats 65-75 s apart (88-96 before). The live bot's address budget
(`userRateLimit`, checked 2026-12-11) is not a constraint at these rates.

Fork `6a5f4a3b4` (that fix) on sats 2026-12-11 11:50 UTC and the live bot 12:10 UTC, with the strategy's keep margin
(`KEEP_WINDOW` 8%: a resting entry order is kept until the price is 8% above it, new ones are placed within 5%;
backtests in `bots:docs/research/RESULTS.md`, "Keep margin"). The live bot's 429s come in bursts at the 5-minute candle
refresh (45-106 an hour on 2026-12-11, growing with the open trades) while the meter shows 230-280 weight a minute:
the meter does not add candleSnapshot's extra weight per 60 candles returned, so it reads low for candles.

Order: A, B, C in the fork (tests with the setting on and off, `fork/test.sh --docker`), then D in the strategy and
a sats run with C on, then the address budget of the live bot checked against the meter's numbers before live.

## Shorts follow can_short

Done (2026-12-09, commit `rpc: shorts follow the strategy's can_short`). On futures with `can_short = False`,
`/show_config` reported `short_allowed: true` (it only checked the trading mode), so FreqUI and FreqDroid offered shorts,
and a force entry with side short opened one, past the strategy. Now `short_allowed` is false for such a strategy
(webserver mode, with no bot, keeps the trading-mode check), a short force entry is refused, and Telegram's `/help`
lists `/forceshort` only when the strategy can short. No setting: stock behaviour here is a bug, and a good first
upstream pull request. Tests in `tests/rpc/test_rpc_can_short.py`. Deployed to sats 2026-12-09, the live bot 2026-12-10.

Merged upstream 2026-12-12 (freqtrade/freqtrade#13812, merge `bd06b0c96` on `develop`), in a reviewed form that
differs from the fork commit:

| | Fork (`rpc: shorts follow the strategy's can_short ...`) | Upstream (`428aaae68` + `6c5a19560` by xmatthias) |
|---|---|---|
| Short check | in `_force_entry_validations(pair, order_side)`, for every force entry | own `_force_entry_side_validations(is_short)`, **only for a new trade**: a force entry that adds to an open short passes (the Spot check moved there too) |
| `_force_entry_validations` | signature unchanged | `order_side` argument removed |
| Telegram `/show_config` | still the trading-mode check (`short_allowed` true) | passes `can_short` |
| Telegram menu, `/forceshort` with no pair | `/forceshort` still in the command menu; pair buttons offered | hidden from the menu; refused with the message before the buttons |
| Telegram `/help` | `/forceshort` hidden | same |
| Tests, docs | `tests/rpc/test_rpc_can_short.py`; no docs | in `test_rpc.py`, `test_rpc_apiserver.py`, `test_rpc_telegram.py`; `docs/configuration.md`, `rest-api.md`, `telegram-usage.md` |

On the first release tag that contains it (check with `git merge-base --is-ancestor bd06b0c96 <tag>`): drop the fork's
feature commit and its FORK.md commit (`fork: shorts follow can_short`) in the rebase, delete
`tests/rpc/test_rpc_can_short.py` with it, and keep upstream's code as is. Then re-check on sats, where LadderFlip has
`can_short = False`: `/show_config` and FreqUI give `short_allowed: false`, a short force entry is refused, and
Telegram hides `/forceshort`. The only behaviour change for the bots is the add-to-an-open-short case, which can't
happen while `can_short = False`. The later fork commits in `rpc.py` / `telegram.py` (graceful pause, isolated margin,
`/historic_balance`) touch other hunks, so they should rebase cleanly; check anyway.

## Backtest speed: closed-trade profit

Done (2026-12-09, commit `persistence: backtests read the closed-trade profit from a running total`). In backtests,
`Trade.get_total_closed_profit()` summed every closed trade on each call, and `wallets.get_starting_balance()` calls it
for every stake calculation: quadratic in the trade count (81% of a 7-year LadderFlip exit-research run, measured by
the research session's `LFX._budget` workaround in `bots:user_data/strategies/ladder_flip_exit_research.py`, which can
go once the research runs on the fork). Now a running total kept as trades close, with `sum()`'s compensated
summation, so values are bit-identical (`tests/persistence/test_bt_total_profit.py`). Checked on LadderFlip5k
2025-01-01..07-01: the same 1245 trades in every column, 254 s -> 246 s; the saving grows with the trade count (the
stock sum costs 0.2 ms a call at 10k closed trades). No setting: results do not change. Upstream candidate.

## Crypto and HIP-3 in one pairlist

Want: the top N coins by volume across crypto perps and HIP-3, in one bot and one strategy.

No fork. Freqtrade supports HIP-3 with `exchange.hip3_dexes`; the old trader, hook and willr bots used it
(`bots:configs/config_hyperliquid_trader.json`):

```json
"hip3_dexes": ["xyz"],
"ccxt_config":       { "options": { "fetchMarkets": { "types": ["swap", "hip3"] } } },
"ccxt_async_config": { "options": { "fetchMarkets": { "types": ["swap", "hip3"] } } }
```

With `"swap"` in the list the bot trades main perps and xyz together, and VolumePairList (top 15 by 30-day volume)
ranks both. Limits:

- The whole bot must be isolated (`exchange/hyperliquid.py:124`). LadderFlip already is (1x isolated).
- One stake currency per bot: dexes with other collateral than USDC are filtered out.
- HYPE stays blacklisted (the hedge coin).
- LadderFlip's research covers crypto only. HIP-3 coins need their own pre-registered test, and data is short
  (Hyperliquid serves about 17 days of 5m candles). The copytrade market tape records Hyperliquid trades,
  HIP-3 included, since 2026-10-07; check whether it covers the dexes wanted.

## Add or remove margin of isolated positions

Done (2026-12-09, commit `strategy: adjust_isolated_margin callback (add or remove margin of isolated positions)`),
not needed by LadderFlip or the hedge (its short is cross); written as an upstream candidate. A strategy callback
`adjust_isolated_margin(trade, current_time, current_rate, current_profit, liquidation_price, max_add, max_remove)`
returns margin to add (> 0) or remove (< 0). Pieces:

- `Exchange.adjust_isolated_margin` (ccxt `add_margin` / `reduce_margin`, no `@retrier`: not idempotent);
  `Exchange.uses_isolated_margin_adjustment` refuses isolated futures on exchanges without `addMargin` /
  `reduceMargin` (Bybit in ccxt 4.5.94), and skips the callback in spot / cross.
- `Trade.margin_adjustment` (new column; the migration gate moved to it). `max_remove` from
  `leverage/liquidation_price.py:removable_isolated_margin`: down to the margin at max leverage, less an unrealized
  loss.
- Liquidation (dry-run, backtests): `wallet_balance = stake_amount + margin_adjustment` for isolated; Hyperliquid's
  isolated formula reads `wallet_balance` when given (the upstream test passes 0 there, so it falls back to
  `stake_amount`). Bybit's dry formula ignores extra margin, but Bybit is refused anyway.
- Wallet: `_update_dry` and `Trade.total_open_trades_stakes` count the adjustment as used.
- Live: `process_isolated_margin()` after position adjustment; backtests: `_check_isolated_margin_for_candle` at the
  candle open, before exit and liquidation checks.
- Known simplification: a partial exit keeps `margin_adjustment` (exchanges may release part of it); live reads the
  liquidation price from the exchange.

Tests: `tests/freqtradebot/test_isolated_margin.py`; docs: `docs/strategy-callbacks.md` ("Adjust isolated margin").
Upstream: open an issue with this API before a pull request.

## API memory leak

Done (2026-12-12, commits `system: keep the older GC generations' thresholds` and `rpc: read the wallet history
without reflecting its table`). The live bot's Freqtrade grew from ~400 MB to its 1.4 GB cap in under 3 hours on 2026-12-11
and was OOM-killed, in steps during FreqDroid/FreqUI polling, flat with the apps closed (the live bot's server doc).
- **GC thresholds (the cause).** `gc_set_threshold()` set `(50_000, 500, 1000)`: on Python 3.14 the older generations
  were next to never collected, so reference cycles that outlived one young collection were never freed. Every API
  request that loads trades with their orders (`/trades`, `/balance`, `/profit_all`, ...) left its Trade <-> Order
  objects behind, ~1.5 MB a request with the live bot's 201 trades / 1,753 orders (`gc.collect()` freed all of them). Now
  `(50_000, g1, g2)`, the older generations keep the defaults: 600 loads of the live bot's trades 1,169 MB -> ~340 MB (flat),
  and faster than the defaults. Test `tests/test_gc_setup.py`.
  Merged upstream 2026-12-13 (freqtrade/freqtrade#13815, merge `c8e9c5864` on `develop`), in **trade mode only**:
  xmatthias kept `(50_000, 500, 1000)` for backtesting and hyperopt (faster there). Upstream:
  `gc_set_threshold(live=args.get("command") == "trade")` in `main.py`; live calls `gc.set_threshold(50_000)`
  (the other two keep their values), everything else as before; tests in `tests/test_main.py`. The fork commit
  applies `(50_000, g1, g2)` to every command. On the first release tag that contains it (`git merge-base
  --is-ancestor c8e9c5864 <tag>`): drop `system: keep the older GC generations' thresholds` in the rebase (it takes
  `tests/test_gc_setup.py` with it), keep upstream's code, and keep this FORK.md commit (it also holds
  `/historic_balance`). Both bots run `freqtrade trade`, so nothing changes for them: check on sats that memory stays
  flat under FreqUI/FreqDroid polling. Backtests, hyperopt and `webserver` mode (FreqUI backtests) go back to
  `(50_000, 500, 1000)`.
- **`/historic_balance`.** `read_sql("wallet_history")` reflected the table on every call, ~68 KB kept per call. Now a
  select on the model's table. Test `test_api_historic_balance_no_reflection`. Upstream has the same code: a pull
  request candidate.
- Checked by replaying the live bot's 14:00-14:45 API log (1,868 requests, FreqDroid + FreqUI, at 3x) against a dry run of
  the live bot's config and a copy of its database in the fork image: 450 -> 1,276 MB before, 448 -> 508 MB (flat) after.
  With a small database (20 trades) the replay did not grow either way: the leak scales with the trade history.
- Deployed to sats and the live bot 2026-12-12 00:44/00:50 UTC (`58ad85557`), with the exchange websocket back on
  (off since 2026-12-10 for a growth that was most likely this leak).
- Not the cause: the message websocket (clients reading, frozen, reconnecting), `MALLOC_ARENA_MAX`, the exchange
  websocket (off on the live bot since 2026-12-10, likely the same leak then).

## Orders not found by their id

Done (2026-12-12, commit `exchange: look for an order not found by its id in the open orders`; deployed to sats and
the live bot 2026-12-12 00:44/00:50 UTC in `58ad85557`, on in both configs),
setting `exchange.fetch_order_open_fallback`, needs
`fetch_open_orders_all` (Hyperliquid). On 2026-12-11 Hyperliquid's `orderStatus` answered `unknownOid` for one of
the live bot's resting orders while `frontendOpenOrders` listed it; every other resting order
was found, and once the order was cancelled `orderStatus` found it again. `cancel_open_orders_of_trade` fetches each
open order before cancelling it, so the trade's target exit was skipped 48 times (each try also spent
~35 s in `fetch_order`'s 5 retries). Unstuck by hand: the order cancelled on Hyperliquid, its row marked cancelled,
the bot restarted.
- `Exchange.fetch_order`: on `OrderNotFound`, `_fetch_order_from_open_orders` looks the id up in
  `fetch_open_orders_all()` (one `frontendOpenOrders` call per perp dex, weight 20) and returns that order, with a
  warning. Not open, or the list fails: `RetryableOrderError` and the retries as before (a list call per try).
- Open orders only: `historicalOrders` keeps only the newest ~2,000 order events (the live bot's reached back ~20 hours),
  and the failure seen was on an open order. A closed order `orderStatus` does not find still fails as before.
- `validate_poll_open_orders` checks both settings. Tests `tests/exchange/test_fetch_order_open_fallback.py`.

## Hyperliquid fills summed as decimals

Done (2026-12-22, commit `exchange: sum Hyperliquid fills as decimals`; deployed to sats and the live bot 2026-12-22). A bug in upstream's
`Hyperliquid._adjust_hyperliquid_order` (upstream 7fea5ea24, "hyperliquid filled for partial orders"), no setting:
Hyperliquid gives no average price, so Freqtrade fetches the order's fills, and if their sum is below ccxt's `filled`
it takes the sum (for reduce-only orders capped by a smaller position). The sum was a float sum, so a complete order
filled in parts could come out just below its size. On the live bot an add of 4.7 filled
as 4.6 + 0.1 and was stored as 4.699999999999999; the trade held 7.9999..., its exit rounded that down to the
0.1 step and sold 7.9 of the 8.0, and 0.1 stayed on the exchange untracked.
- The fills are summed with `FtPrecise`, so 4.6 + 0.1 is 4.7 and only a genuinely smaller fill replaces `filled`.
- `remaining` is calculated the same way (4.7 - 4.6 is 0.1; added 2026-12-24 after the upstream review; deployed to sats and the live bot 2026-12-28).
- Test: `test_hyperliquid_fetch_order` (an order of 4.7 filled as 4.6 + 0.1). Upstream:
  merged 2026-12-25 (freqtrade/freqtrade#13851, merge `0de5aca47` on `develop`).

## A stop finishes the running iteration

Done (2026-12-22, commit `worker: a SIGTERM waits for the running iteration (stop_after_loop)`; deployed to sats and
the live bot 2026-12-22).
Setting `"stop_after_loop": true`. Upstream turns SIGTERM (`docker stop`, `docker compose up --force-recreate`) into a
`KeyboardInterrupt` raised wherever the main thread is, so a stop can land between the exchange accepting an order and
the database storing it. On the live bot, a waiting first entry was moved (old order
cancelled, a new buy placed) and the container was recreated seconds later: the new
order was on Hyperliquid but not in the database. On start Freqtrade saw only the cancelled old order and laid a new
one, and it never looks for exchange orders it does not know, so the stray order rested untracked and filled later,
and when the trade exited it sold only its own half of the position. The rest stayed on the exchange untracked.
- `start_trading`'s SIGTERM handler asks `Worker.request_stop()` first. With the setting on and the bot inside an
  iteration, the stop is held (logged "SIGTERM received: stopping once the current iteration has finished.") and the
  bot exits with the usual `KeyboardInterrupt` at the next sleep (`Worker._idle_sleep`, between iterations and in the
  `TemporaryError` retry wait), or after the iteration in `Worker.run`.
- Stops at once as before: the setting off, a SIGTERM while the bot sleeps between iterations, a second SIGTERM, or a
  SIGTERM during start-up (no worker yet). Ctrl-C (SIGINT) is unchanged.
- Docker kills the container after `stop_grace_period` anyway: the bots' compose files give 90 s, which an iteration
  normally stays well under (start-up's pairlist scan runs before the worker loop, and a stop there exits at once).
- Tests: `tests/freqtradebot/test_stop_after_loop.py` (including a real SIGTERM through `start_trading`).
- Upstream: the bug was fixed another way (freqtrade/freqtrade#13855, merged 2026-12-28, merge `1f56aaaae` on `develop`;
  issue #13854). A SIGTERM is held only while an order is being placed and saved (`util/delay_sigterm.py`, around entries,
  exits and stoploss orders), always, with no setting; the rest of the iteration is still interrupted. When a release has
  it, decide whether the fork's `stop_after_loop` still adds enough to keep. If it goes, take the setting out of the
  bots' configs too.

## Dry run: limit orders fill on a price touch

Done (2026-12-23, commit `exchange: dry-run limit orders fill on a candle touch (dry_run_touch_fills)`; deployed
to sats 2026-12-23, no use for a live bot). Setting `exchange.dry_run_touch_fills` (default false). Stock Freqtrade fills a dry-run limit order only when the
order book crosses it at the moment the bot checks (`_dry_is_price_crossed`), so a dip between two checks is missed.
On sats (2026-12-23) XYZ-NBIS's first entry rested at 91.464 from 11:57 to 14:47; the price was under it on and off
from 14:30 to 14:38 (low 90.76) and sats checked at 14:30:29, 14:32:27, 14:36:46 and 14:40:20 (about 100 resting
orders, each book fetched in turn), each time with the ask above. A resting live order fills on such a dip and backtests
fill on the candle's low, so the dry run filled less than both.
- `create_dry_run_order` stores on a plain limit order `ft_touch_ref`: the open of the candle it is placed in and, when
  the websocket has it, that candle's high and low so far (`Exchange._dry_touch_ref`).
- `check_dry_limit_order_filled` (not the immediate check at creation, not stoplosses): when the book does not cross,
  `Exchange._dry_price_touched` looks at the pair's candles at the strategy timeframe that the bot already holds
  (`_klines`, then the websocket's, which add the forming candle; the last 50): a buy fills on a later candle's low at
  or below its price, or on a new low at or below it in the candle it was placed in (sells with highs). The fill is at
  the limit price with the maker fee, as a resting order. An order rebuilt from the database (a restart) has no
  reference and watches from the next candle.
- No exchange calls. The fill is found at the next check, so its time is when the bot sees it, not when the price
  touched; the forming candle comes only from a pair the websocket watches (otherwise a touch counts once its candle
  is closed and cached). A stale websocket candle at placement could let an earlier low count: not seen, not guarded.
- Tests: `tests/exchange/test_dry_run_touch_fills.py`. Docs: `configuration.md` (exchange table).

## Backtest: exits after an entry within the candle

Done (2026-12-24, commits `optimize: don't exit at open after an entry filled within the candle` and `optimize: margin
and resting exit callbacks see the entry price in its candle`). An upstream bug, no setting; backtesting only, so there
is nothing to deploy to the bots. A limit entry or add below the open (above, for shorts) fills after the candle opened,
but the exit checks of that candle still ran at its open, so a trade could sell at a price from before its entry.
- `Backtesting._get_current_rate`: the open, or the worst price of the entries that filled in this candle if that is
  worse for an exit. Used by exit signals, `custom_exit`, `adjust_trade_position` and, in the fork's second commit,
  `adjust_isolated_margin` and `resting_exit_orders`. Fills of resting entry orders already counted from the next
  candle on.
- LadderFlip: its target exits avoid this since 2026-12-09 (`_closed_after_last_fill` in the strategy); the same-candle
  `cetp_exit` cases (68 of 18,385 trades in the corrected LFX_base, -$527) did not. Stored backtests are not re-run and keep that part.
- Left: ROI exits, and resting take-profits placed in the candle a stock entry filled in, can still use a high from
  before the entry.
- Upstream: issue freqtrade/freqtrade#13856, PR #13857, merged 2026-12-29 (merge `c6e9dea47` on `develop`). At the
  first release that contains it, drop the first commit only; the second needs `_get_current_rate` (same name upstream).
- Different upstream: open orders are recognised by `order.ft_is_open`, and the order of a position adjustment is also
  proposed at `_get_current_rate` (`_enter_trade`), not at the open. The fork still proposes it at the open, so an add in
  the candle of an entry can get another price after the move: compare a LadderFlip backtest before and after.
- Tests: `test_backtest_detail.py` (tc60-62), `test_backtesting_adjust_position.py`,
  `test_backtest_resting_exit_orders.py`, `test_isolated_margin.py`.

## Trade count vs wins and losses (FreqDroid)

Not a Freqtrade bug. Example: 10 trades = 6 wins + 1 loss + 3 open, and 2 of the open trades are
only waiting limit orders. `/profit`'s `trade_count` includes open trades; a fully cancelled unfilled entry is deleted,
so it is not counted; a trade closed at exactly 0 counts as a win. `/profit` already returns `closed_trade_count`:
FreqDroid should show W/L/open from it.

## Balance: open-order margin and the dry-run wallet history

Done (2026-12-14, commits `wallets: wallet history counts unfilled dry-run positions at their collateral` and
`rpc: futures balance counts the margin held by open orders`; deployed to sats and the live bot 2026-12-14
10:05/10:17 UTC in `f54b40a6a`). Two ways the shown balance was too low with resting
ladders. Upstream has the same code in both places. The wallet history fix was merged upstream 2026-12-24
(freqtrade/freqtrade#13838, merge `98b7264b6` on `develop`); the balance fix is open as freqtrade/freqtrade#13850
(branch `pr/balance-order-margin`).
- **Futures `/balance`** (FreqUI balance panel, bot comparison "Balance", the starting-capital %): the stake currency
  counted only `free`, and positions add their collateral + PnL. Margin the exchange holds for open, unfilled
  orders was in neither. For example, with a total of 4,000 and a hold of 1,000 (resting entries,
  no positions), `/balance` showed 3,000 and -25% on a 4,000 capital. Now `free + max(used - position
  collateral, 0)`, and the same amount is added to the bot's share: 4,000. Never below `free`, so an
  exchange that leaves positions out of `used`, or a proxy coin with only `free` (Binance BNFCR), shows what it did.
  Tests `test_rpc_balance_futures_open_orders`; `test_rpc_balance_futures` had an impossible wallet (used 1,000,
  total 0), now consistent.
- **Dry-run wallet history** (FreqUI wallet chart, daily at 00:07): `_update_dry` makes every open trade a position,
  also those with nothing filled. The snapshot took their collateral off the stake row and valued the position at
  `rate * 0 = 0` (negative with leverage), so each pending ladder dropped its stake. Sats 2026-12-14: 9,729.52 =
  10,016.47 - 286.95 (20 unfilled trades). Now a position with no size counts at its collateral, as `/balance`
  already did. Test `test_record_wallet_state_unfilled_position`. Snapshots already stored stay as they were.
- **Unified and portfolio margin accounts on Hyperliquid** (2026-12-15, commit `rpc: balance of unified Hyperliquid
  accounts adds up to the account's equity`; on the live bot since 2026-12-15 11:19 UTC in
  `freqtrade-fork-hedge:76bdfbcf0`; not on sats, a dry run never reads this). Their USDC `total` is everything on the perp side:
  idle USDC plus the perp account value (order margin, positions and their PnL). Under portfolio margin Hyperliquid
  lowers the USDC `hold` by the credit of the other coins (HYPE value x its LTV 0.65), below 0 with a large spot leg,
  and shows the same credit as a USDT0 balance of 0 with a negative hold. So `free` (total - hold) is buying power, not
  money owned. With a 30% hedge, `/balance` showed a total about 28% and a bot total about 8% above
  the equity. Now `Exchange.balance_total_is_equity()` (Hyperliquid: a futures bot on such an account) makes `/balance`
  value USDC at its total less what the position rows show, other coins at their total, and drop credit-only coins.
  `free` is untouched, and so are stake sizes: the ladder may still borrow against the spot leg, as the hedge test
  (H0) assumed. Tests `test_rpc_balance_futures_total_is_equity` (account snapshots), `test_hyperliquid_balance_total_is_equity`.
- **Wallet history of those accounts** (2026-12-16, commit `wallets: wallet history of unified Hyperliquid accounts
  adds up to the account's equity`; on the live bot since 2026-12-16 10:03 UTC in `freqtrade-fork-hedge:c794b24d5`; a dry
  run never uses this): the daily snapshot (00:07 UTC, the equity chart) took the open PnL off USDC while
  the position margin already followed the mark price, so it was lost. USDC is
  now the equity less what the position rows show, as in `/balance`. The larger error on the live bot's chart was the hedge's
  legs, stored as not bot managed (fixed on `codeskraps-hedge`, HEDGE.md). Test
  `test_record_wallet_state_total_is_equity`.

## Dropped

- **Spot and perps in one bot.** `trading_mode` covers the whole bot, and mixing them would touch the exchange setup,
  the trade model, the wallet, the pairlists and the backtest data. The hedge book covers the one spot coin needed.
- **Per-pair margin mode** (cross for perps, isolated for HIP-3). All isolated is fine; the hedge's cross short sits
  outside Freqtrade's trades.
