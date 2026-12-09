# resting_entry_orders: the strategy declares the entry limit orders that should rest.
import logging
from datetime import timedelta
from itertools import count
from unittest.mock import MagicMock

import pytest

from freqtrade.enums import State
from freqtrade.exceptions import InsufficientFundsError
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.persistence import Order, Trade
from freqtrade.strategy import LimitOrder
from freqtrade.util.datetime_helpers import dt_now
from tests.conftest import EXMS, get_patched_freqtradebot, log_has_re


PAIR = "ETH/USDT"


def _order_from_db(order_id, pair, params=None):
    return Order.order_by_id(order_id).to_ccxt_object()


def _cancel(order_id, pair, amount):
    order = Order.order_by_id(order_id).to_ccxt_object()
    order["status"] = "canceled"
    return order


def _bot(mocker, conf, position_adjustment: bool = True) -> FreqtradeBot:
    conf["position_adjustment_enable"] = position_adjustment
    freqtrade = get_patched_freqtradebot(mocker, conf)
    freqtrade.state = State.RUNNING
    ids = count(1)

    def create_order(pair, ordertype, side, amount, rate, **kwargs):
        return {
            "id": f"rest{next(ids)}",
            "symbol": pair,
            "status": "open",
            "side": side,
            "type": ordertype,
            "amount": amount,
            "price": rate,
            "filled": 0.0,
            "remaining": amount,
            "cost": 0.0,
            "average": None,
            "fee": None,
        }

    mocker.patch.multiple(
        EXMS,
        create_order=MagicMock(side_effect=create_order),
        fetch_order=MagicMock(side_effect=_order_from_db),
        cancel_order_with_result=MagicMock(side_effect=_cancel),
        get_rate=MagicMock(return_value=2.0),
        get_fee=MagicMock(return_value=0.0),
        get_min_pair_stake_amount=MagicMock(return_value=1.0),
        get_max_pair_stake_amount=MagicMock(return_value=10000.0),
    )
    return freqtrade


def _strategy_orders(mocker, freqtrade: FreqtradeBot, wanted) -> MagicMock:
    """resting_entry_orders returns wanted(trade); returns a mock recording the trades."""
    calls = MagicMock()

    def resting_entry_orders(self, pair, trade, **kwargs):
        calls(trade)
        return wanted(trade)

    mocker.patch.object(type(freqtrade.strategy), "resting_entry_orders", resting_entry_orders)
    return calls


def _open_prices(trade: Trade) -> list[float]:
    return sorted(o.ft_price for o in trade.open_orders)


def _next_candle(mocker, freqtrade: FreqtradeBot) -> None:
    later = freqtrade._current_candle() + timedelta(hours=1)
    mocker.patch.object(freqtrade, "_current_candle", return_value=later)


def _fill(trade: Trade, price: float) -> None:
    order = next(o for o in trade.open_orders if o.ft_price == price)
    order.status = "closed"
    order.filled = order.amount
    order.remaining = 0
    order.average = order.price
    order.order_filled_date = dt_now()
    order.ft_is_open = False
    trade.recalc_trade_from_orders()
    Trade.commit()


OPENING = [LimitOrder(2.0, 50.0, tag="first"), LimitOrder(1.9, 30.0)]


def test_entry_signal_places_the_set(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    calls = _strategy_orders(mocker, freqtrade, lambda trade: OPENING)

    assert freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)

    calls.assert_called_once_with(None)
    trade = Trade.get_open_trades()[0]
    assert trade.enter_tag == "sig"
    assert trade.nr_of_successful_entries == 0
    orders = trade.open_orders
    assert [o.ft_price for o in orders] == [2.0, 1.9]
    assert [round(o.ft_amount * o.ft_price, 6) for o in orders] == [50.0, 30.0]
    assert [o.ft_order_tag for o in orders] == ["first", "sig"]
    assert all(c.kwargs["ordertype"] == "limit" for c in freqtrade.exchange.create_order.mock_calls)


def test_none_on_entry_signal_enters_as_usual(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    _strategy_orders(mocker, freqtrade, lambda trade: None)

    assert freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)

    trade = Trade.get_open_trades()[0]
    assert len(trade.open_orders) == 1
    assert trade.open_orders[0].ft_price == 2.0
    assert round(trade.open_orders[0].ft_amount * 2.0, 6) == 100.0


def test_reconcile_only_when_due(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    calls = _strategy_orders(mocker, freqtrade, lambda trade: OPENING)
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)

    freqtrade.process_resting_orders()  # same candle, no fill
    assert calls.call_count == 1

    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()
    assert calls.call_count == 2
    freqtrade.process_resting_orders()
    assert calls.call_count == 2


def test_same_set_keeps_the_orders(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    _strategy_orders(mocker, freqtrade, lambda trade: OPENING)
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    _next_candle(mocker, freqtrade)

    freqtrade.process_resting_orders()

    assert freqtrade.exchange.cancel_order_with_result.call_count == 0
    assert freqtrade.exchange.create_order.call_count == 2


def test_changed_set_replaces_only_the_difference(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    wanted = {"orders": OPENING}
    _strategy_orders(mocker, freqtrade, lambda trade: wanted["orders"])
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    kept = next(o.order_id for o in Trade.get_open_trades()[0].open_orders if o.ft_price == 1.9)
    wanted["orders"] = [LimitOrder(1.85, 20.0), LimitOrder(1.9, 30.0), LimitOrder(1.95, 50.0)]
    _next_candle(mocker, freqtrade)

    freqtrade.process_resting_orders()

    trade = Trade.get_open_trades()[0]  # not deleted while its unfilled order was replaced
    cancel = freqtrade.exchange.cancel_order_with_result
    assert cancel.call_count == 1  # only 2.0, which is no longer wanted
    assert _open_prices(trade) == [1.85, 1.9, 1.95]
    assert kept in [o.order_id for o in trade.open_orders]
    # The new orders are placed closest to the price first
    assert [c.kwargs["rate"] for c in freqtrade.exchange.create_order.mock_calls[2:]] == [
        1.95,
        1.85,
    ]

    wanted["orders"] = [LimitOrder(1.85, 20.0), LimitOrder(1.9, 30.0)]
    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()  # a level dropped: only that one is cancelled
    assert cancel.call_count == 2
    assert freqtrade.exchange.create_order.call_count == 4
    assert _open_prices(trade) == [1.85, 1.9]


def test_fill_while_cancelling_retries_next_loop(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    wanted = {"orders": OPENING}
    calls = _strategy_orders(mocker, freqtrade, lambda trade: wanted["orders"])
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    trade = Trade.get_open_trades()[0]

    def cancel_part_filled(order_id, pair, amount):
        order = _cancel(order_id, pair, amount)
        order.update(filled=order["amount"] / 2, remaining=order["amount"] / 2, average=2.0)
        return order

    freqtrade.exchange.cancel_order_with_result.side_effect = cancel_part_filled
    wanted["orders"] = [LimitOrder(1.95, 50.0), LimitOrder(1.9, 30.0)]
    _next_candle(mocker, freqtrade)

    freqtrade.process_resting_orders()

    assert freqtrade.exchange.create_order.call_count == 2  # nothing placed on stale state
    assert trade.nr_of_successful_entries == 1
    assert _open_prices(trade) == [1.9]

    freqtrade.exchange.cancel_order_with_result.side_effect = _cancel
    freqtrade.process_resting_orders()  # same candle, but the fill makes it due again
    assert calls.call_count == 3
    assert _open_prices(trade) == [1.9, 1.95]


def test_empty_set_removes_an_unfilled_trade(mocker, default_conf_usdt, caplog) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    wanted = {"orders": OPENING}
    _strategy_orders(mocker, freqtrade, lambda trade: wanted["orders"])
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    wanted["orders"] = []
    _next_candle(mocker, freqtrade)
    caplog.set_level(logging.INFO)

    freqtrade.process_resting_orders()

    assert Trade.get_open_trades() == []
    # The strategy dropped the set: a cancel, not a failed replacement
    assert log_has_re(r"Buy order fully cancelled\. Removing Trade", caplog)
    assert not log_has_re(r"Could not place the resting entry orders", caplog)
    assert not log_has_re(r"to be replaced by new limit order", caplog)


def test_unplaceable_set_removes_an_unfilled_trade(mocker, default_conf_usdt, caplog) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    wanted = {"orders": OPENING}
    _strategy_orders(mocker, freqtrade, lambda trade: wanted["orders"])
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    wanted["orders"] = [LimitOrder(price=1.5, stake=60.0)]
    freqtrade.exchange.create_order.side_effect = InsufficientFundsError("not enough")
    _next_candle(mocker, freqtrade)
    caplog.set_level(logging.INFO)

    freqtrade.process_resting_orders()

    assert Trade.get_open_trades() == []
    assert log_has_re(r"Could not place the resting entry orders", caplog)


def test_fill_makes_the_set_due_and_adds_rest(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)

    def ladder(trade):
        if trade is None or trade.nr_of_successful_entries == 0:
            return [LimitOrder(2.0, 50.0)]
        filled = {o.ft_price for o in trade.orders if o.filled}
        return [LimitOrder(p, 10.0, tag=f"add{p}") for p in (1.9, 1.8, 1.6) if p not in filled]

    calls = _strategy_orders(mocker, freqtrade, ladder)
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    trade = Trade.get_open_trades()[0]

    _fill(trade, 2.0)
    freqtrade.process_resting_orders()  # same candle, but a fill
    assert calls.call_count == 2
    assert _open_prices(trade) == [1.6, 1.8, 1.9]
    assert freqtrade.exchange.cancel_order_with_result.call_count == 0

    # A filled add leaves the set and the open orders alike: nothing is replaced
    _fill(trade, 1.9)
    freqtrade.process_resting_orders()
    assert calls.call_count == 3
    assert _open_prices(trade) == [1.6, 1.8]
    assert freqtrade.exchange.cancel_order_with_result.call_count == 0
    assert trade.nr_of_successful_entries == 2


def test_more_orders_need_position_adjustment(mocker, default_conf_usdt, caplog) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, position_adjustment=False)
    _strategy_orders(mocker, freqtrade, lambda trade: OPENING)

    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)

    assert _open_prices(Trade.get_open_trades()[0]) == [2.0]
    assert log_has_re(r"More than one resting entry order .* position_adjustment_enable", caplog)


def test_rejected_order_does_not_replace_the_set(mocker, default_conf_usdt, caplog) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    create = freqtrade.exchange.create_order.side_effect

    def refuse_19(pair, ordertype, side, amount, rate, **kwargs):
        if rate == 1.9:
            raise InsufficientFundsError("not enough")
        return create(pair, ordertype, side, amount, rate, **kwargs)

    freqtrade.exchange.create_order.side_effect = refuse_19
    _strategy_orders(mocker, freqtrade, lambda trade: OPENING)
    caplog.set_level(logging.WARNING)

    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    trade = Trade.get_open_trades()[0]
    assert _open_prices(trade) == [2.0]
    assert log_has_re(r"Unable to place LimitOrder\(price=1.9", caplog)

    _next_candle(mocker, freqtrade)
    freqtrade.process_resting_orders()
    assert freqtrade.exchange.cancel_order_with_result.call_count == 0


def test_resting_entries_are_not_repriced(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt)
    _strategy_orders(mocker, freqtrade, lambda trade: OPENING)
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    replace_order = mocker.patch.object(freqtrade, "replace_order")

    freqtrade.manage_open_orders()

    assert freqtrade.exchange.fetch_order.call_count == 2
    replace_order.assert_not_called()


@pytest.mark.parametrize("state,graceful", [(State.PAUSED, False), (State.PAUSED, True)])
def test_paused_unfilled_trades_are_not_reconciled(
    mocker, default_conf_usdt, state, graceful
) -> None:
    default_conf_usdt["graceful_pause"] = graceful
    freqtrade = _bot(mocker, default_conf_usdt)
    calls = _strategy_orders(mocker, freqtrade, lambda trade: OPENING)
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    freqtrade.state = state
    _next_candle(mocker, freqtrade)

    freqtrade.process_resting_orders()

    assert calls.call_count == 1
