# graceful_pause: while paused, adds keep running and unfilled first entries are cancelled.
import logging
import re
from unittest.mock import MagicMock

import pytest

from freqtrade.constants import CANCEL_REASON
from freqtrade.enums import State
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.persistence import Order, Trade
from freqtrade.rpc import RPC
from tests.conftest import (
    EXMS,
    create_mock_trades,
    create_mock_trades_usdt,
    get_patched_freqtradebot,
    log_has_re,
)


def _order_from_db(order_id, pair, params=None):
    return Order.order_by_id(order_id).to_ccxt_object()


def _patch_cancel(mocker) -> MagicMock:
    def cancel(order_id, pair, amount):
        order = Order.order_by_id(order_id).to_ccxt_object()
        order["status"] = "canceled"
        return order

    mocker.patch(f"{EXMS}.fetch_order", side_effect=_order_from_db)
    mocker.patch(f"{EXMS}.get_rate", return_value=2.0)  # for the cancel notification
    return mocker.patch(f"{EXMS}.cancel_order_with_result", side_effect=cancel)


def _bot(mocker, conf, graceful_pause: bool, state: State) -> FreqtradeBot:
    conf["graceful_pause"] = graceful_pause
    freqtrade = get_patched_freqtradebot(mocker, conf)
    freqtrade.state = state
    return freqtrade


@pytest.mark.parametrize(
    "state,graceful_pause,add_expected",
    [
        (State.RUNNING, False, True),
        (State.RUNNING, True, True),
        (State.PAUSED, False, False),  # stock: no adds while paused
        (State.PAUSED, True, True),
    ],
)
def test_graceful_pause_adds(
    mocker, default_conf_usdt, fee, caplog, state, graceful_pause, add_expected
) -> None:
    default_conf_usdt["position_adjustment_enable"] = True
    freqtrade = _bot(mocker, default_conf_usdt, graceful_pause, state)
    mocker.patch.multiple(
        EXMS,
        get_rate=MagicMock(return_value=10),
        fetch_ticker=MagicMock(return_value={"bid": 10, "ask": 12, "last": 11}),
        get_min_pair_stake_amount=MagicMock(return_value=1),
        get_fee=fee,
    )
    create_mock_trades(fee)
    caplog.set_level(logging.DEBUG)
    execute_entry = mocker.patch.object(freqtrade, "execute_entry")
    freqtrade.strategy.adjust_trade_position = MagicMock(return_value=(10, "add"))

    freqtrade.process_open_trade_positions()

    assert freqtrade.strategy.adjust_trade_position.call_count > 0
    assert execute_entry.called is add_expected
    if add_expected:
        assert all(c.kwargs["mode"] == "pos_adjust" for c in execute_entry.call_args_list)
    assert log_has_re(r"Position adjustment aborted .* PAUSED", caplog) is not add_expected


@pytest.mark.parametrize("is_short", [False, True])
def test_cancel_unfilled_entries(mocker, default_conf_usdt, fee, caplog, is_short) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, True, State.PAUSED)
    cancel_mock = _patch_cancel(mocker)
    create_mock_trades_usdt(fee, is_short)
    open_before = {t.id for t in Trade.get_open_trades()}
    # Trade 4 waits on its first entry (no fill); the others hold positions.
    unfilled = Trade.get_trades_proxy(pair="NEO/USDT", is_open=True)[0]
    assert unfilled.has_open_orders and unfilled.nr_of_successful_entries == 0
    order_id = unfilled.open_orders[0].order_id

    freqtrade.cancel_unfilled_entries()

    assert cancel_mock.call_count == 1
    assert cancel_mock.call_args.args[0] == order_id
    assert {t.id for t in Trade.get_open_trades()} == open_before - {unfilled.id}
    assert log_has_re(r"Bot paused \(graceful_pause\): cancelling the unfilled entry", caplog)
    assert log_has_re(r".* order fully cancelled\. Removing .* from database", caplog)
    assert log_has_re(rf".* order {re.escape(CANCEL_REASON['PAUSED'])}.*", caplog)

    # Exit orders of the other trades are untouched; a second pass does nothing.
    cancel_mock.reset_mock()
    freqtrade.cancel_unfilled_entries()
    assert cancel_mock.call_count == 0


def test_cancel_unfilled_entries_keeps_partial_fill(mocker, default_conf_usdt, fee) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, True, State.PAUSED)
    cancel_mock = _patch_cancel(mocker)
    create_mock_trades_usdt(fee)
    trade = Trade.get_trades_proxy(pair="NEO/USDT", is_open=True)[0]
    order = trade.open_orders[0]
    order.filled = order.amount / 2  # partly filled first entry: a position
    order.remaining = order.amount - order.filled
    Trade.commit()

    freqtrade.cancel_unfilled_entries()

    assert cancel_mock.call_count == 0
    assert trade.id in {t.id for t in Trade.get_open_trades()}


@pytest.mark.parametrize(
    "state,graceful_pause,called",
    [
        (State.RUNNING, True, False),
        (State.PAUSED, False, False),  # stock: resting first entries stay and can fill
        (State.PAUSED, True, True),
    ],
)
def test_process_cancels_unfilled_entries_only_on_graceful_pause(
    mocker, default_conf_usdt, state, graceful_pause, called
) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, graceful_pause, state)
    mocker.patch.object(freqtrade, "enter_positions")
    cancel = mocker.patch.object(freqtrade, "cancel_unfilled_entries")

    freqtrade.process()

    assert cancel.called is called


@pytest.mark.parametrize("graceful_pause", [False, True])
def test_rpc_pause_message(mocker, default_conf_usdt, graceful_pause) -> None:
    freqtrade = _bot(mocker, default_conf_usdt, graceful_pause, State.RUNNING)
    result = RPC(freqtrade)._rpc_pause()
    assert freqtrade.state == State.PAUSED
    assert ("keep their adds" in result["status"]) is graceful_pause
