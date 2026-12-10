# exchange.poll_open_orders: the open orders of all pairs once per loop, each order on its
# own only when it left the open orders or filled more.
import logging
from itertools import count
from unittest.mock import MagicMock

import pytest

from freqtrade.enums import State
from freqtrade.exceptions import TemporaryError
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.persistence import Order, Trade
from freqtrade.strategy import LimitOrder
from tests.conftest import EXMS, get_patched_freqtradebot, log_has_re


PAIR = "ETH/USDT"


def _order_from_db(order_id, pair, params=None):
    return Order.order_by_id(order_id).to_ccxt_object()


def _cancel(order_id, pair, amount):
    order = Order.order_by_id(order_id).to_ccxt_object()
    order["status"] = "canceled"
    return order


def _bot(mocker, conf, poll: bool) -> FreqtradeBot:
    conf["exchange"]["poll_open_orders"] = poll
    conf["position_adjustment_enable"] = True
    conf["unfilledtimeout"] = {"entry": 1000, "exit": 1000}
    freqtrade = get_patched_freqtradebot(mocker, conf)
    freqtrade.state = State.RUNNING
    ids = count(1)

    def create_order(pair, ordertype, side, amount, rate, **kwargs):
        return {
            "id": f"o{next(ids)}",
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
        fetch_open_orders_all=MagicMock(side_effect=_snapshot),
        get_rate=MagicMock(return_value=2.0),
        get_fee=MagicMock(return_value=0.0),
        get_min_pair_stake_amount=MagicMock(return_value=1.0),
        get_max_pair_stake_amount=MagicMock(return_value=10000.0),
    )
    return freqtrade


def _snapshot() -> dict:
    """The exchange's open orders: every order the bot has open."""
    orders = [o.to_ccxt_object() for t in Trade.get_open_trades() for o in t.open_orders]
    return {o["id"]: o for o in orders}


def _resting(mocker, freqtrade: FreqtradeBot, wanted: dict) -> None:
    def resting_entry_orders(self, pair, trade, **kwargs):
        return wanted["orders"]

    mocker.patch.object(type(freqtrade.strategy), "resting_entry_orders", resting_entry_orders)


def _two_open_orders(mocker, freqtrade: FreqtradeBot) -> Trade:
    _resting(mocker, freqtrade, {"orders": [LimitOrder(2.0, 50.0), LimitOrder(1.9, 30.0)]})
    assert freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    trade = Trade.get_open_trades()[0]
    assert len(trade.open_orders) == 2
    return trade


def test_poll_off_fetches_each_order(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, poll=False)
    _two_open_orders(mocker, freqtrade)

    freqtrade.manage_open_orders()

    freqtrade.exchange.fetch_open_orders_all.assert_not_called()
    assert freqtrade.exchange.fetch_order.call_count == 2


def test_poll_on_uses_the_snapshot(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, poll=True)
    trade = _two_open_orders(mocker, freqtrade)

    freqtrade.manage_open_orders()

    assert freqtrade.exchange.fetch_open_orders_all.call_count == 1
    assert freqtrade.exchange.fetch_order.call_count == 0
    assert len(trade.open_orders) == 2


def test_poll_fetches_orders_that_left_the_snapshot(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, poll=True)
    trade = _two_open_orders(mocker, freqtrade)
    filled = trade.open_orders[0]

    def filled_on_exchange(order_id, pair, params=None):
        order = _order_from_db(order_id, pair)
        if order_id == filled.order_id:
            order.update(
                status="closed", filled=order["amount"], remaining=0.0, average=order["price"]
            )
        return order

    freqtrade.exchange.fetch_order.side_effect = filled_on_exchange
    freqtrade.exchange.fetch_open_orders_all.side_effect = lambda: {
        k: v for k, v in _snapshot().items() if k != filled.order_id
    }

    freqtrade.manage_open_orders()

    assert [c.args[0] for c in freqtrade.exchange.fetch_order.mock_calls] == [filled.order_id]
    assert trade.nr_of_successful_entries == 1
    assert len(trade.open_orders) == 1


def test_poll_fetches_orders_that_filled_more(mocker, default_conf_usdt) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, poll=True)
    trade = _two_open_orders(mocker, freqtrade)
    partly = trade.open_orders[1]

    def snapshot():
        orders = _snapshot()
        orders[partly.order_id].update(filled=1.0, remaining=orders[partly.order_id]["amount"] - 1)
        return orders

    freqtrade.exchange.fetch_open_orders_all.side_effect = snapshot

    freqtrade.manage_open_orders()

    assert [c.args[0] for c in freqtrade.exchange.fetch_order.mock_calls] == [partly.order_id]


def test_poll_falls_back_when_the_snapshot_fails(mocker, default_conf_usdt, caplog) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, poll=True)
    _two_open_orders(mocker, freqtrade)
    freqtrade.exchange.fetch_open_orders_all.side_effect = TemporaryError("down")
    caplog.set_level(logging.WARNING)

    freqtrade.manage_open_orders()

    assert freqtrade.exchange.fetch_order.call_count == 2
    assert log_has_re(r"Could not fetch the open orders, fetching each order instead", caplog)


@pytest.mark.parametrize("poll,fetches", [(False, 1), (True, 0)])
def test_resting_reconcile_cancels_with_the_snapshot(
    mocker, default_conf_usdt, poll, fetches
) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, poll=poll)
    wanted = {"orders": [LimitOrder(2.0, 50.0), LimitOrder(1.9, 30.0)]}
    _resting(mocker, freqtrade, wanted)
    freqtrade._execute_entry_signal(PAIR, 100.0, "sig", False)
    trade = Trade.get_open_trades()[0]
    freqtrade.manage_open_orders()
    freqtrade.exchange.fetch_order.reset_mock()
    wanted["orders"] = [LimitOrder(1.95, 50.0), LimitOrder(1.9, 30.0)]
    mocker.patch.object(freqtrade._resting, "due", return_value=True)

    freqtrade.process_resting_orders()

    assert freqtrade.exchange.cancel_order_with_result.call_count == 1
    assert freqtrade.exchange.fetch_order.call_count == fetches  # before the cancel
    assert sorted(o.ft_price for o in trade.open_orders) == [1.9, 1.95]
