# Changes we could send to Freqtrade

These changes run in a fork based on 2026.12 (2026.11 until 2026-12-31). Most came from running a strategy with many resting limit orders and
position adjustments on Hyperliquid futures. Bugs were checked against `develop` at `1d01198bf` (2026-12-24).

Prepared with AI help (Claude), as was the code.

**Merged so far:** #13812 (`can_short`), #13815 (GC thresholds), #13818 (backtest slowdown), #13837 (wallet history
reflection), #13838 (dry-run wallet history, item 1), #13851 (Hyperliquid partial fills, item 2), #13855 (stop while placing an order,
item 4), #13857 (backtest exits after an entry within the candle, item 5), #13871 (minimum stake after rounding, item 7). All of them are in release 2026.12,
and the fork uses upstream's versions.

## Overview

| # | Change | Type | State |
|---|---|---|---|
| 1 | Dry-run wallet history loses unfilled entries | Bug | #13838, merged 2026-12-24 |
| 2 | Hyperliquid: partial fills summed as floats leave a remainder behind | Bug | #13851, merged 2026-12-25 |
| 3 | Futures `/balance` leaves out margin held by open orders | Bug | #13850, open |
| 4 | SIGTERM can lose an order that was just placed | Bug | #13855, merged 2026-12-28 |
| 5 | Backtest: an entry filled within a candle can be sold at that candle's open | Bug | #13857, merged 2026-12-29 |
| 6 | Hyperliquid unified accounts: balance and wallet history are off | Bug | Builds on 3 |
| 7 | Minimum stake falls below the exchange minimum after rounding | Bug | #13871, merged 2026-12-29 |
| 8 | Hyperliquid: the first candle download runs into the rate limit | Bug | Confirmed on `develop`, fix to be chosen |
| 18 | Candle websocket: pairs are dropped when the bot's loops start late | Bug | Seen on 2026.11, same code on `develop`, not reproduced there yet |
| 9 | Several position adjustments per backtest candle | Feature | Discuss first |
| 10 | Several resting orders per trade | Feature, large | Discuss first (#10074) |
| 11 | Add or remove margin on isolated positions | Feature | Discuss first |
| 12-17 | Opinionated changes | Setting or opt-in | May not fit upstream |

## Bugs

**1. Dry-run wallet history loses unfilled entries** (#13838, merged)
Each entry order that has not filled yet lowers the recorded total by its stake. `/balance` already handles this.

**2. Hyperliquid: partial fills summed as floats** (#13851, merged)
- `_adjust_hyperliquid_order` adds up the fills as floats. An order of 4.7 filled as 4.6 + 0.1 is stored as
  4.699999999999999.
- The exit amount is then rounded down a step, so a small position stays on the exchange that the bot no longer
  tracks. This happened on a live bot.
- Fix: sum with `FtPrecise`. It changes a few lines, plus a test case.

**3. Futures `/balance` leaves out margin held by open orders** (#13850)
- The stake currency counts only `free`, and positions are added on top. Margin held by unfilled orders is in neither.
- Example: 700 free, 200 held by orders, 100 in a position. The stake currency shows 700 instead of 900.
- PR: the coin's total less the position collateral, in a helper the wallet history shares. The first version added the
  part of `used` that positions don't explain, but exchanges calculate `used` differently, or don't report it.
- Collateral is now calculated at the entry price: some exchanges report it at mark price, which hid the open profit.
  This also changes new wallet history entries.
- The bot's own balance adds only the unfilled part of a trade's first entry, so waiting adds don't show up as profit.
- 2026-12-29: the code is fine for xmatthias. He wants to run it on a live account before merging.
- In cross margin, a proxy coin (BNFCR) still uses `free`, as its total doesn't contain the other coins.
- Tested live on Hyperliquid only. The fork still runs the first version.

**4. SIGTERM can lose an order that was just placed** (#13854, #13855, merged)
- `docker stop` raises `KeyboardInterrupt` wherever the bot is. If that is between the exchange accepting an order and
  the database storing it, the bot never learns about the order. This happened on a live bot: the order filled later
  and left an untracked position.
- Fork: the bot finishes the running iteration first, and a second SIGTERM stops it at once. This is behind a setting,
  `stop_after_loop`.
- Merged in another form: the stop is held only while an order is being placed and saved, with no setting. The fork keeps its
  setting for orders and margin changes upstream's version doesn't cover.

**5. Backtest: an entry filled within a candle can be sold at that candle's open** (#13856, #13857, merged)
- After a limit entry (or an add) fills below the open, `custom_exit` is still checked at the same candle's open. The
  trade then sells at a price from before it bought.
- Reproduced on `develop` with a short strategy (`fork/evidence/backtest-lookahead/`), BTC/USDT 1h, October and
  November 2026: 33 of 38 exits were in the candle that filled the entry, and in 23 of them the price did not get back
  to the sell price in that hour. None with `--timeframe-detail 1m`.
- PR: use the entry price instead of the open in the candle the entry fills. ROI exits have a
  smaller version of it when an order fills in a later candle than it was placed in (4 cases, not in the PR).
- Before merging, xmatthias also made position adjustments propose their order at that entry price.

**6. Hyperliquid unified and portfolio margin accounts**
- `free` is buying power there and can include credit against other coins, so `/balance` can show more than the account
  is worth. The daily wallet history also misses the open profit of positions.
- Fix: use the account's total equity and subtract what the position rows already show.
- Checked on a live account, not reproduced in a test on `develop`.

## General improvements

**7. Minimum stake falls below the exchange minimum after rounding** (#13871, merged)
- On `develop`, a pair at 790 USDC with a 0.01 amount step and a 10 USDC minimum gets a minimum stake of 10.50. The
  amount is cut to 0.01, so the order is worth 7.90 and the exchange refuses it.
- The 1.5x stoploss reserve doesn't cover it either: 15 USDC is also cut to 0.01.
- Fix (branch `pr/min-stake-rounding`, rebased on `develop` 2026-12-28): the minimum stake of entries is at least the
  value of the smallest amount that reaches the exchange's minimum. No setting. Checks on existing positions stay as
  they are. In backtesting, a replaced order is checked at its new rate, as live does.
- PR opened 2026-12-28 without an issue. It is always on: xmatthias saw no point in a setting. Stakes that would
  need more than 30% are skipped, so backtests with small stakes can change.
- Changed in review: the raised stake of a replaced order is checked against the available balance again.
- The first CI run failed: hyperopt removes the ccxt objects, and the new minimum read the precision mode from them. Fixed
  with a second commit the same day. Before a PR, also run the backtesting and hyperopt steps of upstream's `ci.yml`.
- Not in the PR (mentioned there): the "Min Stake" column of `list-pairs` still shows the plain minimum.
- Related: #10026 (closed), a Binance stake at the minimum that was cut to an amount of 0.

**8. Hyperliquid: the first candle download runs into the rate limit**
- At startup every pair and timeframe is downloaded with the exchange's full candle limit, 5,000 on Hyperliquid. With many
  of them this uses up the limit per minute, and the retries fail too until the next full minute.
- Measured 2026-12-30 with `develop` at `45cee843e`, ccxt 4.5.94 and its default `rateLimit`, 30 pairs on 5m, 1h and 1d (90
  downloads): 206 429 errors, 10 downloads given up, 67 s. With at most 1,000 candles (1d: 200): no errors, 27 s.
- In our tests the errors started after about 155,000 candles in a clock minute, some 31 requests of 5,000. ccxt counts
  a candle request as 4 whatever its size, so its rate limiter lets this through. Hyperliquid's docs give 20 plus an
  extra weight per 60 candles, without saying how much.
- Workaround without code: `exchange._ft_has_params` with `ohlcv_candle_limit` (and `ohlcv_candle_limit_per_timeframe` for 1d).
  Not a 1h value per timeframe: it also replaces `funding_fee_candle_limit` (500, the most Hyperliquid returns), so positions
  open longer than 500 hours miss funding.
- Possible fixes: a lower candle limit for Hyperliquid (it also caps `startup_candle_count`), or a cost in ccxt that
  depends on the number of candles (no errors, but a slower start). An earlier ccxt pull request for a higher fixed cost was
  closed unmerged (ccxt/ccxt#29454).
- Refreshing a cached pair also asks for the full limit. That alone was no problem in a test: 25 full refreshes got no 429s and
  took 6.2 s, 25 small ones 5.0 s. The fork asks only for the missing candles, behind `ohlcv_partial_refresh`.

**18. Candle websocket: pairs are dropped when the bot's loops start late**
- `ExchangeWS.cleanup_expired` removes a pair when its candles were not requested for the timeframe plus 20 s. The bot asks
  for them once per candle, in its loop. When one loop starts more than 20 s later in its candle than the loop before,
  all pairs expire at once, their cached candles are deleted, and the refresh goes to REST. The websocket is then
  subscribed again, and the same can happen at the next candle.
- Seen 2026-12-30 on a dry-run bot with 30 pairs on 5m and loops that can take over a minute: 197 removals and 226 REST
  fallbacks in one hour. With 300 s instead of 20 s: none and 18 in 30 minutes (one loop gap in that time was over the stock
  limit).
- Same code on `develop` at `885588ad4` (2026-12-31). Before a PR: reproduce it there with a short script.
- Possible fix: a larger margin, for example one more candle. Old data can't be used by this: `_try_build_from_websocket`
  still wants the previous candle and a recent update. Fork: `exchange.ws_ohlcv_expiry_margin`, default 20.

## Features to discuss first

**9. Several position adjustments per backtest candle** (`backtest_adjustments_per_candle`, default 1)
Backtesting adjusts a trade once per candle, while live can do it several times. This is a documented limitation. The
setting lets a ladder of adds fill at every level the candle reaches. Item 5 should be settled first.

**10. Several resting orders per trade** (related to #10074)
- Two optional callbacks return the full list of entry or take-profit orders that should rest on a trade. The bot
  places and cancels only the differences, live and in backtesting.
- Why: a ladder that rests on the exchange catches fast moves that a bot loop misses.
- This is the largest change: about 2,600 lines with tests and docs, and a new column on the orders table. It would
  need splitting up, and agreement on the callbacks before any PR.
- Later (noted 2026-12-27): once #13850 and #13855 are settled, post one short comment on #10074, in our own words.
  The issue is still a discussion with nothing implemented. Say what the two callbacks look like, what we learned, and
  ask whether this direction would be considered. Don't offer the code yet.
  - Learned: polling each order runs into API rate limits, resting orders hold margin from placement, and only the
    changed orders should be replaced.
  - The entry side has run live since 2026-12-10. The take-profit side has only been used in research strategies, so
    don't call it proven live.
  - The take-profit side would also cover much of #7499 (take profit on the exchange): mention it in the same comment,
    don't post there too.

**11. Add or remove margin on isolated positions** (`adjust_isolated_margin` callback)
Lets a strategy move the liquidation price of an open position, or free unused margin. About 730 lines and a new column
on the trades table. We don't use it ourselves yet, so it is low priority.

## Opinionated: may not fit upstream

| # | Change | Why we made it | Why upstream may not want it |
|---|---|---|---|
| 12 | `graceful_pause`: while paused, adds keep running and unfilled first entries are cancelled | We pause to wind down, and open trades still need their planned adds | #11539 chose the opposite on purpose: paused trades can only shrink, and existing orders stay |
| 13 | `stoploss = None`: trades without a stop | `-0.99` shows a stop that isn't real and raises the minimum stake reserve from 1.05x to 1.5x | #2226 declined it: a large negative value already does the job, and it may encourage risky setups |
| 14 | `open_date_from_fill`: a trade's age starts at its first fill | Our limit entries can wait for hours, which distorts ROI times and durations | Changes what `open_date` means |
| 15 | `dry_run_touch_fills`: dry-run limit orders fill when a candle touches the price | Dry run missed fills that the live bot and backtests got | Optimistic: a touch does not guarantee a real fill |
| 16 | `poll_open_orders` and `fetch_order_open_fallback`: read all open orders in one call, and look there when an order isn't found by its id | One request per order is too much with 100 resting orders. Hyperliquid once failed to find an open order by id, which blocked an exit | Hyperliquid only, and mostly useful together with 10 |
| 17 | `api_meter`: logs API rate-limit use each minute | Needed to find the cause of 429 errors | A diagnostic tool with Hyperliquid's costs written into the code |

## Possible way of working

1. **Bugs (items 1 to 8, and 18):** small, separate PRs, without an issue for the same change: xmatthias doesn't want both, as it
   splits the comments over two places. The finding, the checks and the fix go in the PR description.
2. **Open now:** #13850. No new PR until it is done.
3. **Items 9 to 11:** one issue each, and no PR until the design is agreed.
4. **Items 12 to 17:** a yes or no is enough. Whatever doesn't fit stays in the fork.
