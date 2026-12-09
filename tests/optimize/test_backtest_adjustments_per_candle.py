# backtest_adjustments_per_candle: several position adjustments within one backtest candle.
from unittest.mock import MagicMock

import pandas as pd
import pytest

from freqtrade.optimize.backtesting import Backtesting
from tests.conftest import EXMS, patch_exchange


PAIR = "UNITTEST/BTC"
LEVELS = [1.9, 1.8, 1.6]  # resting add prices below the 2.1 entry


def _row(hour: int, open_: float, high: float, low: float) -> list:
    return [
        pd.Timestamp(year=2020, month=1, day=1, hour=hour, minute=0),
        open_,
        high,
        low,
        open_,  # close
        0,  # enter_long
        0,  # exit_long
        0,  # enter_short
        0,  # exit_short
        "",  # enter_tag
        "",  # exit_tag
    ]


def _backtesting(default_conf, fee, mocker, per_candle: int | None) -> Backtesting:
    mocker.patch(f"{EXMS}.get_fee", fee)
    mocker.patch(f"{EXMS}.get_min_pair_stake_amount", return_value=0.00001)
    mocker.patch(f"{EXMS}.get_max_pair_stake_amount", return_value=float("inf"))
    patch_exchange(mocker)
    default_conf.update(
        {
            "stake_amount": 100.0,
            "dry_run_wallet": 1000.0,
            "strategy": "StrategyTestV3",
            "use_exit_signal": False,
        }
    )
    if per_candle is not None:
        default_conf["backtest_adjustments_per_candle"] = per_candle
    backtesting = Backtesting(default_conf)
    backtesting._set_strategy(backtesting.strategylist[0])
    strategy = backtesting.strategy
    strategy.position_adjustment_enable = True
    strategy.minimal_roi = {0: 10}  # no exit in these candles
    strategy.stoploss = -0.99
    return backtesting


def _ladder(strategy) -> None:
    """Each add rests at its own level; the next one is placed once the previous one filled."""

    def adjust_trade_position(trade, **kwargs):
        k = trade.nr_of_successful_entries
        if trade.has_open_orders or k > len(LEVELS):
            return None
        return 10.0, f"add{k}"

    def custom_entry_price(trade, proposed_rate, **kwargs):
        if trade is None:
            return proposed_rate
        return LEVELS[trade.nr_of_successful_entries - 1]

    strategy.adjust_trade_position = adjust_trade_position
    strategy.custom_entry_price = custom_entry_price


@pytest.mark.parametrize(
    "per_candle,filled,open_add,after_next",
    [
        (None, [1.9], None, 3),  # stock: one adjustment per candle
        (1, [1.9], None, 3),
        (2, [1.9, 1.8], None, 4),  # limit reached: the next add waits for the next candle
        (10, [1.9, 1.8], 1.6, 4),  # the low (1.7) does not reach 1.6: that add rests
    ],
)
def test_ladder_fills_every_level_the_candle_reaches(
    default_conf, fee, mocker, per_candle, filled, open_add, after_next
):
    backtesting = _backtesting(default_conf, fee, mocker, per_candle)
    _ladder(backtesting.strategy)
    trade = backtesting._enter_trade(PAIR, row=_row(4, 2.1, 2.2, 2.05), direction="long")
    assert trade and trade.nr_of_successful_entries == 1

    row = _row(5, 2.0, 2.05, 1.7)
    backtesting._check_trade_exit(trade, row, row[0].to_pydatetime())

    entries = [o.ft_price for o in trade.orders if o.ft_order_side == "buy" and not o.ft_is_open]
    assert entries == [2.1, *filled]
    assert trade.nr_of_successful_entries == 1 + len(filled)
    open_orders = [o.ft_price for o in trade.orders if o.ft_is_open]
    assert open_orders == ([open_add] if open_add else [])
    assert trade.is_open
    # The average follows every fill
    stakes = [100.0] + [10.0] * len(filled)
    amounts = [100.0 / 2.1] + [10.0 / p for p in filled]
    assert trade.open_rate == pytest.approx(sum(stakes) / sum(amounts), rel=1e-4)

    # The next candle reaches the resting add (or places the next one)
    row = _row(6, 1.7, 1.75, 1.55)
    backtesting._try_close_open_order(
        trade.select_order("buy", is_open=True), trade, row[0].to_pydatetime(), row
    )
    backtesting._check_trade_exit(trade, row, row[0].to_pydatetime())
    assert trade.nr_of_successful_entries == after_next


def test_add_on_every_call_is_bounded(default_conf, fee, mocker):
    """A strategy that adds on every call adds up to the setting, all at the candle's open."""
    backtesting = _backtesting(default_conf, fee, mocker, 3)
    backtesting.strategy.adjust_trade_position = MagicMock(return_value=(10.0, "dca"))
    trade = backtesting._enter_trade(PAIR, row=_row(4, 2.1, 2.2, 2.05), direction="long")

    row = _row(5, 2.0, 2.05, 1.7)
    backtesting._check_trade_exit(trade, row, row[0].to_pydatetime())

    assert backtesting.strategy.adjust_trade_position.call_count == 3
    assert trade.nr_of_successful_entries == 4
    assert [o.ft_price for o in trade.orders[1:]] == [2.0, 2.0, 2.0]


def test_max_entry_position_adjustment_still_applies(default_conf, fee, mocker):
    backtesting = _backtesting(default_conf, fee, mocker, 10)
    _ladder(backtesting.strategy)
    backtesting.strategy.max_entry_position_adjustment = 1
    trade = backtesting._enter_trade(PAIR, row=_row(4, 2.1, 2.2, 2.05), direction="long")

    row = _row(5, 2.0, 2.05, 1.5)  # reaches every level
    backtesting._check_trade_exit(trade, row, row[0].to_pydatetime())

    assert trade.nr_of_successful_entries == 2
    assert not trade.has_open_orders


def test_partial_exit_is_not_repeated(default_conf, fee, mocker):
    backtesting = _backtesting(default_conf, fee, mocker, 5)
    backtesting.strategy.adjust_trade_position = MagicMock(return_value=(-20.0, "reduce"))
    trade = backtesting._enter_trade(PAIR, row=_row(4, 2.1, 2.2, 2.05), direction="long")

    row = _row(5, 2.0, 2.05, 1.7)
    backtesting._check_trade_exit(trade, row, row[0].to_pydatetime())

    assert backtesting.strategy.adjust_trade_position.call_count == 1
    assert trade.nr_of_successful_exits == 1


@pytest.mark.parametrize("per_candle", [1, 10])
def test_further_adds_do_not_feed_the_exit_at_the_open(default_conf, fee, mocker, per_candle):
    """The exit at the candle's open sees only the first adjustment: the further adds fill later
    in the candle (at its low), so their lower average leads to an exit from the next candle on."""
    backtesting = _backtesting(default_conf, fee, mocker, per_candle)
    _ladder(backtesting.strategy)
    backtesting.strategy.use_exit_signal = True

    def custom_exit(trade, **kwargs):
        return "ladder" if trade.nr_of_successful_entries >= 3 else None

    backtesting.strategy.custom_exit = custom_exit
    trade = backtesting._enter_trade(PAIR, row=_row(4, 2.1, 2.2, 2.05), direction="long")

    row = _row(5, 2.0, 2.05, 1.7)
    assert backtesting._check_trade_exit(trade, row, row[0].to_pydatetime()) is None
    assert trade.is_open
    assert trade.nr_of_successful_entries == (3 if per_candle > 1 else 2)

    # Next candle: the exit at its open
    row = _row(6, 1.95, 2.0, 1.9)
    closed = backtesting._check_trade_exit(trade, row, row[0].to_pydatetime())
    assert (closed is not None) == (per_candle > 1)
