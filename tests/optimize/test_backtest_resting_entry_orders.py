# resting_entry_orders in backtesting: several resting entry orders per trade.
from unittest.mock import MagicMock

import pandas as pd
import pytest

from freqtrade.optimize.backtesting import Backtesting
from freqtrade.persistence import LocalTrade
from freqtrade.strategy import LimitOrder
from tests.conftest import EXMS, patch_exchange


PAIR = "UNITTEST/BTC"
LADDER = (1.9, 1.8, 1.6)


def _row(hour: int, open_: float, high: float, low: float, tag: str = "sig") -> list:
    return [
        pd.Timestamp(year=2020, month=1, day=1, hour=hour, minute=0, tz="UTC"),
        open_,
        high,
        low,
        open_,  # close
        1,  # enter_long
        0,  # exit_long
        0,  # enter_short
        0,  # exit_short
        tag,  # enter_tag
        "",  # exit_tag
    ]


def _time(row):
    return row[0].to_pydatetime()


def _backtesting(default_conf, fee, mocker, position_adjustment: bool = True) -> Backtesting:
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
    backtesting = Backtesting(default_conf)
    backtesting._set_strategy(backtesting.strategylist[0])
    strategy = backtesting.strategy
    strategy.position_adjustment_enable = position_adjustment
    strategy.minimal_roi = {0: 10}  # no exit in these candles
    strategy.stoploss = -0.99
    strategy.adjust_trade_position = MagicMock(return_value=None)  # StrategyTestV3 adds at a loss
    return backtesting


def _strategy_orders(mocker, backtesting: Backtesting, wanted) -> MagicMock:
    calls = MagicMock()

    def resting_entry_orders(self, pair, trade, **kwargs):
        calls(trade, **kwargs)
        return wanted(trade)

    mocker.patch.object(type(backtesting.strategy), "resting_entry_orders", resting_entry_orders)
    return calls


def _ladder(trade):
    """A first entry at 2.0, then an add resting at each level not yet filled."""
    if trade is None or trade.nr_of_successful_entries == 0:
        return [LimitOrder(2.0, 100.0)]
    filled = {o.ft_price for o in trade.orders if o.ft_order_side == "buy" and not o.ft_is_open}
    return [LimitOrder(p, 10.0, tag=f"add{p}") for p in LADDER if p not in filled]


def _filled(trade) -> list[float]:
    return [o.ft_price for o in trade.orders if o.ft_order_side == "buy" and not o.ft_is_open]


def _open(trade) -> list[float]:
    return sorted(o.ft_price for o in trade.orders if o.ft_is_open)


def test_entry_signal_places_the_set_and_fills_what_the_candle_reaches(
    default_conf, fee, mocker
) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    opening = [LimitOrder(2.0, 50.0, tag="first"), LimitOrder(1.9, 30.0)]
    calls = _strategy_orders(mocker, backtesting, lambda trade: opening)
    row = _row(4, 2.1, 2.2, 1.95)

    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    assert trade is not None
    assert calls.call_args.kwargs["proposed_rate"] == 2.1
    assert trade.enter_tag == "sig"
    assert [o.ft_order_tag for o in trade.orders] == ["first", "sig"]
    assert _open(trade) == [1.9, 2.0]  # placed, not filled yet

    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert calls.call_count == 1  # placed this candle: not reconciled again
    assert _filled(trade) == [2.0]
    assert _open(trade) == [1.9]


def test_none_on_entry_signal_enters_as_usual(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _strategy_orders(mocker, backtesting, lambda trade: None)
    row = _row(4, 2.1, 2.2, 2.05)

    trade = backtesting._enter_resting_orders(PAIR, row, "long")

    assert trade is not None
    assert _filled(trade) == [2.1]  # one order at the open, filled as usual
    assert trade.stake_amount == pytest.approx(100.0)


def test_ladder_fills_every_reached_level_best_first(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _strategy_orders(mocker, backtesting, _ladder)
    row = _row(4, 2.1, 2.2, 1.95)
    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert _filled(trade) == [2.0]

    row = _row(5, 2.0, 2.05, 1.7)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert _filled(trade) == [2.0, 1.9, 1.8]
    assert _open(trade) == [1.6]
    amounts = [100.0 / 2.0, 10.0 / 1.9, 10.0 / 1.8]
    assert trade.open_rate == pytest.approx(120.0 / sum(amounts), rel=1e-4)

    # Next candle: the set (1.6) equals the open orders, nothing is replaced
    row = _row(6, 1.75, 1.8, 1.7)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert backtesting.canceled_entry_orders == 0
    assert _open(trade) == [1.6]


def test_changed_set_replaces_only_the_difference(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    wanted = {"orders": [LimitOrder(1.9, 50.0), LimitOrder(1.8, 30.0)]}
    _strategy_orders(mocker, backtesting, lambda trade: wanted["orders"])
    row = _row(4, 2.1, 2.2, 2.05)
    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert _open(trade) == [1.8, 1.9]
    first = next(o for o in trade.open_orders if o.ft_price == 1.9)

    wanted["orders"] = [LimitOrder(1.9, 50.0), LimitOrder(1.85, 30.0)]
    row = _row(5, 2.1, 2.2, 2.05)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert backtesting.canceled_entry_orders == 1  # only 1.8 moved
    assert _open(trade) == [1.85, 1.9]
    assert first in trade.open_orders  # kept, with its order date

    wanted["orders"] = [LimitOrder(1.95, 50.0)]
    row = _row(6, 2.1, 2.2, 2.05)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert backtesting.canceled_entry_orders == 3
    assert _open(trade) == [1.95]
    assert trade in LocalTrade.bt_trades_open_pp[PAIR]


def test_empty_set_removes_an_unfilled_trade(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    wanted = {"orders": [LimitOrder(1.9, 50.0)]}
    _strategy_orders(mocker, backtesting, lambda trade: wanted["orders"])
    row = _row(4, 2.1, 2.2, 2.05)
    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    wanted["orders"] = []

    row = _row(5, 2.1, 2.2, 2.05)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert trade not in LocalTrade.bt_trades_open_pp[PAIR]
    assert backtesting.canceled_trade_entries == 1


def test_exit_at_the_open_does_not_see_this_candles_fills(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _strategy_orders(mocker, backtesting, _ladder)
    backtesting.strategy.use_exit_signal = True

    def custom_exit(trade, **kwargs):
        return "ladder" if trade.nr_of_successful_entries >= 3 else None

    backtesting.strategy.custom_exit = custom_exit
    row = _row(4, 2.1, 2.2, 1.95)
    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    row = _row(5, 2.0, 2.05, 1.7)  # fills 1.9 and 1.8: 3 entries
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert trade.nr_of_successful_entries == 3
    assert trade.is_open
    assert _open(trade) == [1.6]

    row = _row(6, 1.95, 2.0, 1.9)  # the exit at this candle's open
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    exits = [o for o in trade.orders if o.ft_order_side == "sell"]
    assert len(exits) == 1
    assert exits[0].ft_price == pytest.approx(1.95)
    assert _open(trade) == [1.95]  # the resting add was cancelled for the exit


def test_more_orders_need_position_adjustment(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker, position_adjustment=False)
    _strategy_orders(
        mocker, backtesting, lambda trade: [LimitOrder(1.9, 50.0), LimitOrder(1.8, 30.0)]
    )
    row = _row(4, 2.1, 2.2, 2.05)

    trade = backtesting._enter_resting_orders(PAIR, row, "long")

    assert _open(trade) == [1.9]


def test_resting_entries_are_not_repriced(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _strategy_orders(mocker, backtesting, lambda trade: [LimitOrder(1.9, 50.0)])
    backtesting.strategy.adjust_entry_price = MagicMock(return_value=1.95)
    row = _row(4, 2.1, 2.2, 2.05)
    trade = backtesting._enter_resting_orders(PAIR, row, "long")

    row = _row(5, 2.1, 2.2, 2.05)
    backtesting.manage_open_orders(trade, _time(row), row)

    backtesting.strategy.adjust_entry_price.assert_not_called()
    assert _open(trade) == [1.9]


def test_entry_above_the_candle_is_capped_at_its_high(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _strategy_orders(mocker, backtesting, lambda trade: [LimitOrder(2.5, 50.0)])
    row = _row(4, 2.1, 2.2, 2.05)

    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert _filled(trade) == [2.2]


def test_timed_out_order_is_placed_again(default_conf, fee, mocker) -> None:
    """unfilledtimeout applies to resting orders; the next reconcile places the set again."""
    backtesting = _backtesting(default_conf, fee, mocker)
    _strategy_orders(mocker, backtesting, _ladder)
    row = _row(4, 2.1, 2.2, 1.95)
    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    row = _row(5, 2.1, 2.2, 2.05)  # places the adds, reaches none
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    first_ids = {o.order_id for o in trade.orders if o.ft_is_open}
    assert _open(trade) == [1.6, 1.8, 1.9]

    row = _row(6, 2.1, 2.2, 2.05)  # an hour later: past the 10 minute entry timeout
    assert backtesting.manage_open_orders(trade, _time(row), row) is False  # the trade stays
    assert backtesting.timedout_entry_orders == 3
    assert _open(trade) == []
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert _open(trade) == [1.6, 1.8, 1.9]
    assert first_ids.isdisjoint(o.order_id for o in trade.orders if o.ft_is_open)


def test_documented_example(default_conf, fee, mocker) -> None:
    """The DigDeeperStrategy example of docs/strategy-callbacks.md."""
    backtesting = _backtesting(default_conf, fee, mocker)

    def resting_entry_orders(self, pair, trade, current_time, proposed_rate, proposed_stake,
                             side, entry_tag, **kwargs):  # fmt: skip
        if trade is None:
            return [LimitOrder(price=proposed_rate * 0.99, stake=proposed_stake)]
        if trade.nr_of_successful_entries == 0:
            return None
        first = trade.select_filled_orders(trade.entry_side)[0]
        filled = {o.ft_order_tag for o in trade.select_filled_orders(trade.entry_side)}
        return [
            LimitOrder(
                price=first.safe_price * (1 - 0.03 * k), stake=first.stake_amount, tag=f"add{k}"
            )
            for k in (1, 2, 3)
            if f"add{k}" not in filled
        ]

    mocker.patch.object(type(backtesting.strategy), "resting_entry_orders", resting_entry_orders)
    rows = [
        _row(4, 2.0, 2.05, 1.99),  # the first entry rests at 1.98
        _row(5, 2.0, 2.0, 1.97),  # fills it
        _row(6, 1.95, 1.96, 1.85),  # the adds rest from this candle's open: 2 of 3 fill
    ]
    trade = backtesting._enter_resting_orders(PAIR, rows[0], "long")
    for row in rows:
        backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert _filled(trade) == pytest.approx([1.98, 1.98 * 0.97, 1.98 * 0.94], rel=1e-6)
    assert _open(trade) == pytest.approx([1.98 * 0.91], rel=1e-6)
    assert [o.ft_order_tag for o in trade.orders] == ["sig", "add1", "add2", "add3"]
