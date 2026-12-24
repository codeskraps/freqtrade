# resting_exit_orders in backtesting: several resting take-profit orders per trade.
from unittest.mock import MagicMock

import pandas as pd
import pytest

from freqtrade.exchange.exchange import TICK_SIZE
from freqtrade.optimize.backtesting import Backtesting
from freqtrade.persistence import LocalTrade
from freqtrade.strategy import LimitOrder
from freqtrade.strategy.resting_orders import split_refused_exits
from tests.conftest import EXMS, log_has_re, patch_exchange


PAIR = "UNITTEST/BTC"


def _row(hour: int, open_: float, high: float, low: float) -> list:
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
        "sig",  # enter_tag
        "",  # exit_tag
    ]


def _time(row):
    return row[0].to_pydatetime()


def _backtesting(default_conf, fee, mocker) -> Backtesting:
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
    strategy.position_adjustment_enable = True
    strategy.minimal_roi = {0: 10}  # no exit in these candles
    strategy.stoploss = -0.99
    strategy.adjust_trade_position = MagicMock(return_value=None)  # StrategyTestV3 adds at a loss
    return backtesting


def _exit_orders(mocker, backtesting: Backtesting, wanted, method="resting_exit_orders"):
    calls = MagicMock()

    def callback(self, *args, **kwargs):
        calls(**kwargs)
        return wanted(kwargs.get("trade"))

    mocker.patch.object(type(backtesting.strategy), method, callback)
    return calls


def _halves(trade):
    """Half of the position at 2.2, the rest at 2.4; once tp1 filled, the rest at 2.4."""
    tp2 = LimitOrder(2.4, amount=trade.amount, tag="tp2")  # capped at the rest
    if any(o.ft_order_side == "sell" and o.status == "closed" for o in trade.orders):
        return [tp2]
    return [LimitOrder(2.2, amount=trade.amount / 2, tag="tp1"), tp2]


def _resting_exits(trade) -> list[tuple[float, float]]:
    return sorted(
        (o.ft_price, round(o.safe_amount, 6))
        for o in trade.orders
        if o.ft_is_open and o.ft_order_side == "sell"
    )


def _open_trade(backtesting: Backtesting, row) -> LocalTrade:
    """A trade entered at the open of `row` with the stock entry (filled in the candle)."""
    trade = backtesting._enter_trade(PAIR, row, "long")
    assert trade is not None
    return trade


def test_take_profits_rest_once_there_is_a_position(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    calls = _exit_orders(mocker, backtesting, _halves)
    row = _row(4, 2.0, 2.05, 1.95)
    trade = _open_trade(backtesting, row)

    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert trade.nr_of_successful_entries == 1  # the stock entry filled first
    assert calls.call_count == 1
    assert calls.call_args.kwargs["current_rate"] == 2.0
    half = round(trade.amount / 2, 6)
    assert _resting_exits(trade) == [(2.2, half), (2.4, half)]
    assert all(o.ft_resting for o in trade.orders if o.ft_order_side == "sell")
    assert all(o.order_type == "limit" for o in trade.orders if o.ft_order_side == "sell")

    # Same candle again (no fill): not called; next candle, the same set: kept as it is
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert calls.call_count == 1
    ids = [o.order_id for o in trade.open_orders]
    row = _row(5, 2.0, 2.1, 1.95)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert calls.call_count == 2
    assert [o.order_id for o in trade.open_orders] == ids
    assert backtesting.canceled_exit_orders == 0


def test_take_profits_after_an_entry_below_the_open(default_conf, fee, mocker) -> None:
    """The entry fills after the candle's open, so the callback sees its price, not open."""
    backtesting = _backtesting(default_conf, fee, mocker)
    calls = _exit_orders(mocker, backtesting, _halves)
    backtesting.strategy.custom_entry_price = MagicMock(return_value=1.96)
    row = _row(4, 2.0, 2.05, 1.95)
    trade = _open_trade(backtesting, row)

    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert trade.nr_of_successful_entries == 1
    assert calls.call_args.kwargs["current_rate"] == 1.96
    assert calls.call_args.kwargs["current_profit"] == trade.calc_profit_ratio(1.96)

    # Next candle: open again
    row = _row(5, 2.0, 2.1, 1.95)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert calls.call_args.kwargs["current_rate"] == 2.0


def test_take_profits_fill_in_turn_and_the_last_closes(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _exit_orders(mocker, backtesting, _halves)
    row = _row(4, 2.0, 2.05, 1.95)
    trade = _open_trade(backtesting, row)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    amount = trade.amount

    row = _row(5, 2.1, 2.25, 2.05)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert trade.is_open
    assert trade.amount == pytest.approx(amount / 2)
    assert trade.exit_reason == "tp1"
    assert _resting_exits(trade) == [(2.4, round(amount / 2, 6))]
    ids = [o.order_id for o in trade.open_orders]

    row = _row(6, 2.3, 2.5, 2.25)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert [o.order_id for o in trade.orders][-1:] == ids  # tp2 kept, not replaced
    assert not trade.is_open
    assert trade.exit_reason == "tp2"
    assert trade.close_rate == 2.4
    assert trade.close_date == _time(row)
    assert trade not in LocalTrade.bt_trades_open_pp[PAIR]
    assert trade.realized_profit == pytest.approx(trade.close_profit_abs)
    assert trade.close_profit_abs > 0


def test_take_profits_reached_in_one_candle_fill_best_price_first(
    default_conf, fee, mocker
) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _exit_orders(mocker, backtesting, _halves)
    row = _row(4, 2.0, 2.05, 1.95)
    trade = _open_trade(backtesting, row)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    row = _row(5, 2.1, 2.5, 2.05)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert not trade.is_open
    sells = [o for o in trade.orders if o.ft_order_side == "sell"]
    assert [o.ft_price for o in sells] == [2.2, 2.4]
    assert all(o.status == "closed" for o in sells)
    assert trade.close_rate == 2.4


def test_changed_set_replaces_the_changed_take_profits(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    wanted = {"fn": _halves}
    _exit_orders(mocker, backtesting, lambda trade: wanted["fn"](trade))
    row = _row(4, 2.0, 2.05, 1.95)
    trade = _open_trade(backtesting, row)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    tp1 = next(o for o in trade.open_orders if o.ft_price == 2.2)

    wanted["fn"] = lambda trade: [
        LimitOrder(2.2, amount=trade.amount / 2),
        LimitOrder(2.3, amount=trade.amount / 2),
    ]
    row = _row(5, 2.0, 2.1, 1.95)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    half = round(trade.amount / 2, 6)
    assert _resting_exits(trade) == [(2.2, half), (2.3, half)]
    assert backtesting.canceled_exit_orders == 1  # only tp2 moved
    assert tp1 in trade.open_orders  # kept, with its tag
    assert [o.ft_order_tag for o in trade.open_orders] == ["tp1", "resting_exit"]

    wanted["fn"] = lambda trade: []
    row = _row(6, 2.0, 2.1, 1.95)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert _resting_exits(trade) == []
    assert trade.is_open


def test_take_profit_below_the_candle_fills_at_its_low(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    wanted = {"orders": None}
    _exit_orders(mocker, backtesting, lambda trade: wanted["orders"])
    row = _row(4, 2.0, 2.05, 1.95)
    trade = _open_trade(backtesting, row)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert _resting_exits(trade) == []  # None: nothing rests

    wanted["orders"] = [LimitOrder(1.5, amount=trade.amount)]
    row = _row(5, 2.0, 2.1, 1.9)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert not trade.is_open
    assert trade.close_rate == 1.9


def test_exit_at_the_open_cancels_the_take_profits(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    calls = _exit_orders(mocker, backtesting, _halves)
    backtesting.strategy.stoploss = -0.1
    row = _row(4, 2.0, 2.05, 1.95)
    trade = _open_trade(backtesting, row)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    row = _row(5, 1.85, 2.5, 1.7)  # the stoploss at the open comes first
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert calls.call_count == 1
    exits = [o for o in trade.orders if o.ft_order_side == "sell"]
    assert len(exits) == 1
    assert not exits[0].ft_resting
    assert exits[0].ft_order_tag == "stop_loss"
    assert backtesting.canceled_exit_orders == 2


def test_last_take_profit_cancels_the_resting_entries(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)

    def entries(trade):
        if trade is None:
            return [LimitOrder(2.0, 100.0)]
        return [LimitOrder(1.8, 10.0), LimitOrder(1.6, 10.0)]

    _exit_orders(mocker, backtesting, entries, method="resting_entry_orders")
    _exit_orders(mocker, backtesting, lambda trade: [LimitOrder(2.2, amount=trade.amount)])
    row = _row(4, 2.05, 2.1, 1.95)
    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert trade.nr_of_successful_entries == 1
    assert _resting_exits(trade) == []  # no position at the start of the candle

    row = _row(5, 2.0, 2.05, 1.95)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert [o.ft_price for o in trade.open_orders] == [2.2, 1.8, 1.6]

    row = _row(6, 2.1, 2.3, 2.05)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert not trade.is_open
    assert trade.open_orders == []
    assert [o.ft_price for o in trade.orders] == [2.0, 2.2]
    assert backtesting.canceled_entry_orders == 2


def test_take_profits_before_entries_in_a_candle(default_conf, fee, mocker) -> None:
    """A wide candle reaches a take-profit and an add: the take-profit fills first, on the
    position as at the open, and the add follows it."""
    backtesting = _backtesting(default_conf, fee, mocker)

    def entries(trade):
        if trade is None:
            return [LimitOrder(2.0, 100.0)]
        return [LimitOrder(1.8, 10.0)] if trade.nr_of_successful_entries == 1 else []

    _exit_orders(mocker, backtesting, entries, method="resting_entry_orders")
    exits = _exit_orders(
        mocker, backtesting, lambda trade: [LimitOrder(2.2, amount=trade.amount / 2)]
    )
    row = _row(4, 2.05, 2.1, 1.95)
    trade = backtesting._enter_resting_orders(PAIR, row, "long")
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    first_amount = trade.amount

    row = _row(5, 2.0, 2.3, 1.7)
    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert trade.is_open
    assert exits.call_count == 1
    sells = [o for o in trade.orders if o.ft_order_side == "sell"]
    assert [(o.ft_price, o.status) for o in sells] == [(2.2, "closed")]
    assert sells[0].safe_amount == pytest.approx(first_amount / 2)
    assert trade.nr_of_successful_entries == 2
    assert trade.amount == pytest.approx(first_amount / 2 + 10.0 / 1.8)


def test_resting_take_profits_in_the_backtest_loop(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _exit_orders(mocker, backtesting, _halves)
    backtesting.strategy.config["unfilledtimeout"] = {"entry": 10, "exit": 600}  # hourly rows
    rows = [_row(4, 2.0, 2.05, 1.95), _row(5, 2.1, 2.25, 2.05), _row(6, 2.3, 2.5, 2.25)]
    for row in rows:
        backtesting.backtest_loop(row, PAIR, _time(row), "long", True)

    trades = LocalTrade.bt_trades
    assert len(trades) == 1
    assert trades[0].exit_reason == "tp2"
    assert [o.ft_price for o in trades[0].orders] == [2.0, 2.2, 2.4]


def test_timed_out_take_profits_are_placed_again(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    _exit_orders(mocker, backtesting, lambda trade: [LimitOrder(2.4, amount=trade.amount)])
    rows = [_row(4, 2.0, 2.05, 1.95), _row(5, 2.1, 2.2, 2.05)]
    for row in rows:
        backtesting.backtest_loop(row, PAIR, _time(row), "long", True)

    trade = LocalTrade.bt_trades_open[0]
    assert backtesting.timedout_exit_orders == 1  # 30 minutes, the rows are hourly
    assert _resting_exits(trade) == [(2.4, round(trade.amount, 6))]
    assert trade.open_orders[0].order_date == _time(rows[1])


def _documented_example(self, trade, current_time, current_rate, current_profit, **kwargs):
    """resting_exit_orders of docs/strategy-callbacks.md (LadderedTakeProfitStrategy)."""
    exits = trade.select_filled_orders(trade.exit_side)
    held = trade.amount + sum(o.safe_filled for o in exits)
    filled = {o.ft_order_tag for o in exits}
    return [
        LimitOrder(price=trade.open_rate * (1 + 0.02 * k), amount=held / 3, tag=f"tp{k}")
        for k in (1, 2, 3)
        if f"tp{k}" not in filled
    ]


def test_documented_example(default_conf, fee, mocker) -> None:
    backtesting = _backtesting(default_conf, fee, mocker)
    mocker.patch.object(type(backtesting.strategy), "resting_exit_orders", _documented_example)
    row = _row(4, 2.0, 2.02, 1.95)
    trade = _open_trade(backtesting, row)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    held = trade.amount
    third = round(held / 3, 6)
    assert _resting_exits(trade) == [(2.04, third), (2.08, third), (2.12, third)]

    row = _row(5, 2.03, 2.05, 2.0)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert trade.exit_reason == "tp1"
    assert trade.amount == pytest.approx(held * 2 / 3)
    assert backtesting.canceled_exit_orders == 0  # tp2 and tp3 kept

    row = _row(6, 2.06, 2.2, 2.05)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert not trade.is_open
    assert trade.exit_reason == "tp3"
    sells = [o for o in trade.orders if o.ft_order_side == "sell"]
    assert [o.ft_order_tag for o in sells] == ["tp1", "tp2", "tp3"]
    assert sum(o.safe_filled for o in sells) == pytest.approx(held)
    assert backtesting.canceled_exit_orders == 0


def test_take_profits_the_exchange_would_refuse_are_left_out(
    default_conf, fee, mocker, caplog
) -> None:
    """The scenario of tests/freqtradebot/test_resting_exit_orders.py: the same orders are
    left out as live."""
    backtesting = _backtesting(default_conf, fee, mocker)
    orders = [
        LimitOrder(2.4, amount=18.0, tag="far"),
        LimitOrder(2.2, amount=5.0, tag="small"),
        LimitOrder(2.3, amount=25.0, tag="ok"),
    ]
    _exit_orders(mocker, backtesting, lambda trade: orders)
    row = _row(4, 2.0, 2.05, 1.95)
    trade = _open_trade(backtesting, row)
    assert trade.amount == pytest.approx(50.0, rel=0.01)
    trade.amount = 50.0  # as live, without the fee
    mocker.patch(f"{EXMS}.get_min_pair_stake_amount", return_value=20.0)

    backtesting._resting_orders_for_candle(trade, row, _time(row))

    assert _resting_exits(trade) == [(2.3, 25.0)]
    assert log_has_re(r"Leaving out .*tag='small'.*: its stake 11 is below the minimum", caplog)
    assert log_has_re(r"Leaving out .*tag='far'.*position left after it, 16.8", caplog)
    row = _row(5, 2.0, 2.1, 1.95)
    backtesting._resting_orders_for_candle(trade, row, _time(row))
    assert backtesting.canceled_exit_orders == 0  # refused again: the set is not replaced


def test_take_profit_below_the_amount_precision_is_left_out(caplog) -> None:
    trade = LocalTrade(
        pair=PAIR,
        amount=50.0,
        open_rate=2.0,
        stake_amount=100.0,
        fee_open=0.0,
        fee_close=0.0,
        leverage=1.0,
        is_short=False,
        amount_precision=1.0,
        precision_mode=TICK_SIZE,
        contract_size=1.0,
        exchange="binance",
    )
    orders = [LimitOrder(2.2, amount=0.4), LimitOrder(2.4, amount=49.6)]

    place, refused = split_refused_exits(trade, orders, lambda price: None)

    assert refused == [orders[0]]
    assert place == [orders[1]]
    assert log_has_re(r"Leaving out .*price=2.2.*amount is 0 after the exchange", caplog)
