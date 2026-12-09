# resting_exit_orders: the strategy declares the take-profit limit orders that should rest.
import logging
from datetime import timedelta
from unittest.mock import MagicMock

from freqtrade.enums import ExitCheckTuple, ExitType
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.persistence import Order, Trade
from freqtrade.strategy import LimitOrder
from freqtrade.util.datetime_helpers import dt_now
from tests.conftest import log_has_re
from tests.freqtradebot.test_resting_entry_orders import PAIR, _bot, _next_candle


def _resting_exits(mocker, freqtrade: FreqtradeBot, wanted) -> MagicMock:
    """resting_exit_orders returns wanted(trade); returns a mock recording the calls."""
    calls = MagicMock()

    def resting_exit_orders(self, trade, **kwargs):
        calls(trade, **kwargs)
        return wanted(trade)

    mocker.patch.object(type(freqtrade.strategy), "resting_exit_orders", resting_exit_orders)
    return calls


def _fill(freqtrade: FreqtradeBot, trade: Trade, price: float, side: str) -> None:
    """The exchange reports the open order of `side` at `price` as filled."""
    order_obj = next(o for o in trade.open_orders if o.ft_price == price and o.side == side)
    order = order_obj.to_ccxt_object()
    order.update(
        status="closed",
        filled=order["amount"],
        remaining=0.0,
        average=order["price"],
        cost=order["amount"] * order["price"],
    )
    freqtrade.update_trade_state(trade, order_obj.order_id, order)


def _sells(trade: Trade) -> list[tuple[float, float]]:
    return sorted(
        (o.ft_price, round(o.ft_amount, 6))
        for o in trade.open_orders
        if o.ft_order_side == trade.exit_side
    )


def _halves(trade):
    """Half of the position at 2.2, the rest at 2.4; once tp1 filled, the rest at 2.4."""
    tp2 = LimitOrder(2.4, amount=trade.amount, tag="tp2")  # capped at the rest
    if any(o.ft_order_side == "sell" and o.status == "closed" for o in trade.orders):
        return [tp2]
    return [LimitOrder(2.2, amount=trade.amount / 2, tag="tp1"), tp2]


def _entered(mocker, freqtrade: FreqtradeBot) -> Trade:
    """A trade of 50 ETH at 2.0, entered as usual, and filled."""
    assert freqtrade.execute_entry(PAIR, 100.0, 2.0)
    trade = Trade.get_open_trades()[0]
    _fill(freqtrade, trade, 2.0, "buy")
    assert trade.amount == 50.0
    return trade


def test_take_profits_rest_once_there_is_a_position(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    calls = _resting_exits(mocker, freqtrade, _halves)
    assert freqtrade.execute_entry(PAIR, 100.0, 2.0)
    trade = Trade.get_open_trades()[0]

    freqtrade.process_resting_orders()
    assert calls.call_count == 0  # no position yet

    _fill(freqtrade, trade, 2.0, "buy")
    freqtrade.process_resting_orders()

    assert calls.call_count == 1
    assert calls.call_args.kwargs["current_rate"] == 2.0
    assert _sells(trade) == [(2.2, 25.0), (2.4, 25.0)]
    sells = [o for o in trade.open_orders if o.side == "sell"]
    assert all(o.ft_resting for o in sells)
    assert [o.ft_order_tag for o in sells] == ["tp1", "tp2"]
    create = freqtrade.exchange.create_order.mock_calls[-1].kwargs
    assert create["ordertype"] == "limit"
    assert create["reduceOnly"] is False  # spot

    freqtrade.process_resting_orders()  # same candle, no fill
    assert calls.call_count == 1
    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()  # the same set
    assert calls.call_count == 2
    assert freqtrade.exchange.cancel_order_with_result.call_count == 0


def test_changed_set_replaces_the_changed_take_profits(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    wanted = {"fn": _halves}
    _resting_exits(mocker, freqtrade, lambda trade: wanted["fn"](trade))
    trade = _entered(mocker, freqtrade)
    freqtrade.process_resting_orders()
    cancel = freqtrade.exchange.cancel_order_with_result

    tp1 = next(o.order_id for o in trade.open_orders if o.ft_price == 2.2)
    wanted["fn"] = lambda trade: [LimitOrder(2.2, amount=25.0), LimitOrder(2.5, amount=25.0)]
    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()
    assert cancel.call_count == 1  # only tp2 moved
    assert _sells(trade) == [(2.2, 25.0), (2.5, 25.0)]
    assert tp1 in [o.order_id for o in trade.open_orders]

    wanted["fn"] = lambda trade: [LimitOrder(2.3, amount=20.0), LimitOrder(2.5, amount=30.0)]
    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()

    assert cancel.call_count == 3  # both changed
    assert _sells(trade) == [(2.3, 20.0), (2.5, 30.0)]
    assert trade.is_open
    assert trade.get_canceled_exit_order_count() == 0  # replacing is not a failed exit
    assert trade.exit_reason == "resting_exit"

    wanted["fn"] = lambda trade: []
    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()
    assert _sells(trade) == []
    assert trade.is_open


def test_take_profits_are_capped_at_the_amount(mocker, default_conf_usdt, caplog) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    _resting_exits(
        mocker,
        freqtrade,
        lambda trade: [
            LimitOrder(2.2, amount=40.0),
            LimitOrder(2.4, amount=40.0),
            LimitOrder(2.6, amount=10.0),
            LimitOrder(2.8, amount=-1.0),
        ],
    )
    caplog.set_level(logging.WARNING)
    trade = _entered(mocker, freqtrade)

    freqtrade.process_resting_orders()

    assert _sells(trade) == [(2.2, 40.0), (2.4, 10.0)]
    assert log_has_re(r"Ignoring invalid order of resting_exit_orders .*price=2.8", caplog)
    assert log_has_re(r"Resting exit orders .* exceed the trade's amount .*price=2.6", caplog)

    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()  # capped the same way: kept
    assert freqtrade.exchange.cancel_order_with_result.call_count == 0


def test_take_profits_fill_in_turn_and_the_last_closes(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    _resting_exits(mocker, freqtrade, _halves)
    trade = _entered(mocker, freqtrade)
    freqtrade.process_resting_orders()

    _fill(freqtrade, trade, 2.2, "sell")
    assert trade.is_open
    assert trade.amount == 25.0
    assert trade.exit_reason == "tp1"
    freqtrade.process_resting_orders()  # due after the fill: tp2 is still the set
    assert freqtrade.exchange.cancel_order_with_result.call_count == 0
    assert _sells(trade) == [(2.4, 25.0)]

    _fill(freqtrade, trade, 2.4, "sell")
    assert not trade.is_open
    assert trade.exit_reason == "tp2"
    assert trade.close_rate == 2.4
    assert trade.realized_profit > 0


def test_last_take_profit_cancels_the_resting_entries(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)

    def entries(self, pair, trade, **kwargs):
        if trade is None:
            return [LimitOrder(2.0, 100.0)]
        return [LimitOrder(1.8, 10.0), LimitOrder(1.6, 10.0)]

    mocker.patch.object(type(freqtrade.strategy), "resting_entry_orders", entries)
    _resting_exits(mocker, freqtrade, lambda trade: [LimitOrder(2.2, amount=trade.amount)])
    assert freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    trade = Trade.get_open_trades()[0]
    _fill(freqtrade, trade, 2.0, "buy")
    freqtrade.process_resting_orders()
    assert sorted(o.ft_price for o in trade.open_orders) == [1.6, 1.8, 2.2]

    _fill(freqtrade, trade, 2.2, "sell")

    assert not trade.is_open
    assert trade.open_orders == []
    cancelled = [o for o in trade.orders if o.side == "buy" and o.status == "canceled"]
    assert [o.ft_cancel_reason for o in cancelled] == ["cancelled, trade closed"] * 2
    assert Trade.get_open_trades() == []


def test_other_exit_cancels_the_take_profits(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    calls = _resting_exits(mocker, freqtrade, _halves)
    trade = _entered(mocker, freqtrade)
    freqtrade.process_resting_orders()

    assert freqtrade.execute_trade_exit(
        trade, 1.5, exit_check=ExitCheckTuple(exit_type=ExitType.STOP_LOSS)
    )

    sells = [o for o in trade.open_orders if o.side == "sell"]
    assert [(o.ft_price, o.ft_amount, o.ft_resting) for o in sells] == [(1.5, 50.0, False)]
    assert freqtrade.exchange.cancel_order_with_result.call_count == 2
    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()  # exiting: not reconciled
    assert calls.call_count == 1


def test_take_profits_leave_the_stoploss_on_exchange(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    _resting_exits(mocker, freqtrade, _halves)
    trade = _entered(mocker, freqtrade)
    cancel_sl = mocker.patch.object(freqtrade, "cancel_stoploss_on_exchange")

    freqtrade.process_resting_orders()

    assert len(_sells(trade)) == 2
    cancel_sl.assert_not_called()


def test_timed_out_take_profit_is_placed_again(mocker, default_conf_usdt) -> None:
    default_conf_usdt["unfilledtimeout"] = {"entry": 10, "exit": 5, "exit_timeout_count": 1}
    freqtrade = _bot(mocker, default_conf_usdt)
    _resting_exits(mocker, freqtrade, lambda trade: [LimitOrder(2.4, amount=trade.amount)])
    trade = _entered(mocker, freqtrade)
    freqtrade.process_resting_orders()
    replace_order = mocker.patch.object(freqtrade, "replace_order")

    freqtrade.manage_open_orders()  # not timed out: kept, and not repriced
    replace_order.assert_not_called()
    assert _sells(trade) == [(2.4, 50.0)]

    trade.open_orders[0].order_date = dt_now() - timedelta(minutes=10)
    freqtrade.manage_open_orders()
    assert _sells(trade) == []
    assert trade.is_open  # no emergency exit: a resting order's timeout does not count
    assert trade.get_canceled_exit_order_count() == 0

    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()
    assert _sells(trade) == [(2.4, 50.0)]


def test_exit_orders_are_ignored_when_not_implemented(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    assert not freqtrade.strategy._ft_resting_exit_orders
    trade = _entered(mocker, freqtrade)
    freqtrade.process_resting_orders()
    assert _sells(trade) == []
    assert all(not o.ft_resting for o in Order.get_open_orders())


# 50 ETH held, a minimum stake of 20: 2.2 is below the minimum itself (11), 2.4 would leave
# 7 ETH (16.8) after 2.3 and itself fill. Only 2.3 is placed. Same scenario in
# tests/optimize/test_backtest_resting_exit_orders.py.
REFUSED_SCENARIO = [
    LimitOrder(2.4, amount=18.0, tag="far"),
    LimitOrder(2.2, amount=5.0, tag="small"),
    LimitOrder(2.3, amount=25.0, tag="ok"),
]


def test_take_profits_the_exchange_would_refuse_are_left_out(
    mocker, default_conf_usdt, caplog
) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    _resting_exits(mocker, freqtrade, lambda trade: REFUSED_SCENARIO)
    trade = _entered(mocker, freqtrade)
    freqtrade.exchange.get_min_pair_stake_amount.return_value = 20.0
    caplog.set_level(logging.WARNING)

    freqtrade.process_resting_orders()

    assert _sells(trade) == [(2.3, 25.0)]
    assert log_has_re(r"Leaving out .*tag='small'.*: its stake 11 is below the minimum", caplog)
    assert log_has_re(r"Leaving out .*tag='far'.*position left after it, 16.8", caplog)
    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()  # refused again: the set is not replaced
    assert freqtrade.exchange.cancel_order_with_result.call_count == 0
    assert freqtrade.exchange.create_order.call_count == 2  # the entry, then 2.3
