# open_date_from_fill: a trade's open date is its first entry fill, not the placement of its order.
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from freqtrade.configuration import TimeRange
from freqtrade.data import history
from freqtrade.data.history import get_timerange
from freqtrade.optimize.backtesting import Backtesting
from freqtrade.persistence import Order, Trade
from freqtrade.util import dt_now, dt_ts
from tests.conftest import EXMS, get_patched_freqtradebot, patch_exchange


PLACED = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
FILLED = PLACED + timedelta(minutes=37)


def _order(side: str, order_id: str, placed: datetime, filled: datetime | None) -> Order:
    return Order(
        ft_order_side=side,
        ft_pair="ETH/USDT",
        ft_is_open=filled is None,
        ft_amount=10,
        ft_price=2.0,
        order_id=order_id,
        status="open" if filled is None else "closed",
        symbol="ETH/USDT",
        order_type="limit",
        side=side,
        price=2.0,
        average=2.0 if filled else None,
        amount=10,
        filled=10 if filled else 0,
        remaining=0 if filled else 10,
        cost=20 if filled else 0,
        order_date=placed,
        order_filled_date=filled,
    )


def _trade() -> Trade:
    return Trade(
        pair="ETH/USDT",
        stake_amount=20,
        amount=10,
        open_rate=2.0,
        open_date=PLACED,
        fee_open=0.001,
        fee_close=0.001,
        exchange="binance",
        is_open=True,
        leverage=1,
    )


def test_set_open_date_from_entry_fill() -> None:
    trade = _trade()
    trade.orders.append(_order("buy", "o1", PLACED, None))
    trade.set_open_date_from_entry_fill()
    assert trade.open_date_utc == PLACED  # no fill yet

    trade.orders[0] = _order("buy", "o1", PLACED, FILLED)
    trade.set_open_date_from_entry_fill()
    assert trade.open_date_utc == FILLED

    # An add later does not move it; neither does an exit
    later = FILLED + timedelta(hours=3)
    trade.orders.append(_order("buy", "o2", later, later))
    trade.orders.append(_order("sell", "o3", later, later))
    trade.set_open_date_from_entry_fill()
    assert trade.open_date_utc == FILLED


@pytest.mark.parametrize("open_date_from_fill", [False, True])
def test_live_entry_fill_moves_open_date(mocker, default_conf_usdt, open_date_from_fill) -> None:
    default_conf_usdt["open_date_from_fill"] = open_date_from_fill
    freqtrade = get_patched_freqtradebot(mocker, default_conf_usdt)
    freqtrade.strategy.order_filled = MagicMock(return_value=None)
    mocker.patch("freqtrade.freqtradebot.FreqtradeBot._notify_enter")
    mocker.patch(f"{EXMS}.get_trades_for_order", return_value=[])
    mocker.patch("freqtrade.freqtradebot.FreqtradeBot.get_real_amount", return_value=0.0)
    trade = _trade()
    trade.orders.append(_order("buy", "o1", PLACED, None))
    Trade.session.add(trade)
    Trade.commit()

    exchange_order = _order("buy", "o1", PLACED, FILLED).to_ccxt_object()
    exchange_order["lastTradeTimestamp"] = dt_ts(FILLED)
    freqtrade.update_trade_state(trade, "o1", exchange_order)

    assert trade.nr_of_successful_entries == 1
    assert trade.open_date_utc == (FILLED if open_date_from_fill else PLACED)
    # Saved: the open date survives a reload
    Trade.session.expire_all()
    assert Trade.get_trades_proxy(is_open=True)[0].open_date_utc == trade.open_date_utc


def test_onexchange_order_search_starts_at_first_order(mocker, default_conf_usdt) -> None:
    freqtrade = get_patched_freqtradebot(mocker, default_conf_usdt)
    fetch_orders = mocker.patch(f"{EXMS}.fetch_orders", return_value=[])
    trade = _trade()
    trade.open_date = FILLED  # moved to the fill, after its order was placed
    trade.orders.append(_order("buy", "o1", PLACED, FILLED))
    Trade.session.add(trade)
    Trade.commit()

    freqtrade.handle_onexchange_order(trade)

    assert fetch_orders.call_args.args[1] == PLACED - timedelta(seconds=10)


def _backtest(default_conf, fee, mocker, testdatadir, open_date_from_fill):
    default_conf["open_date_from_fill"] = open_date_from_fill
    default_conf["use_exit_signal"] = False
    default_conf["max_open_trades"] = 10
    default_conf["unfilledtimeout"] = {"entry": 600, "exit": 30, "unit": "minutes"}
    mocker.patch(f"{EXMS}.get_fee", fee)
    mocker.patch(f"{EXMS}.get_min_pair_stake_amount", return_value=0.00001)
    mocker.patch(f"{EXMS}.get_max_pair_stake_amount", return_value=float("inf"))
    patch_exchange(mocker)
    default_conf.update(
        {"stake_amount": 100.0, "dry_run_wallet": 1000.0, "strategy": "StrategyTestV3"}
    )
    backtesting = Backtesting(default_conf)
    backtesting._set_strategy(backtesting.strategylist[0])
    backtesting.strategy.minimal_roi = {0: 10}  # no ROI exits: the same trades either way
    backtesting.strategy.stoploss = -0.99
    # Entry limits below the market rest for a while before they fill
    backtesting.strategy.custom_entry_price = lambda proposed_rate, **kwargs: proposed_rate * 0.995
    timerange = TimeRange("date", None, 1517227800, 0)
    data = history.load_data(
        datadir=testdatadir, timeframe="5m", pairs=["UNITTEST/BTC"], timerange=timerange
    )
    processed = backtesting.strategy.advise_all_indicators(data)
    min_date, max_date = get_timerange(processed)
    results = backtesting.backtest(
        processed=deepcopy(processed), start_date=min_date, end_date=max_date
    )["results"]
    Backtesting.cleanup()  # database use back on for the tests after this one
    return results


def _first_fill_ms(orders) -> int:
    return min(o["order_filled_timestamp"] for o in orders if o["ft_is_entry"])


def test_backtest_open_date_from_fill(default_conf, fee, mocker, testdatadir):
    stock = _backtest(deepcopy(default_conf), fee, mocker, testdatadir, False)
    moved = _backtest(default_conf, fee, mocker, testdatadir, True)

    assert not stock.empty
    assert len(stock) == len(moved)
    stock_open = [dt_ts(d) for d in stock["open_date"]]
    moved_open = [dt_ts(d) for d in moved["open_date"]]
    fills = [_first_fill_ms(o) for o in moved["orders"]]
    # Stock: open date is the placement, some entries filled later
    assert any(o < f for o, f in zip(stock_open, fills, strict=True))
    # With the setting: open date is the first fill, the rest is unchanged
    assert moved_open == fills
    assert list(moved["close_date"]) == list(stock["close_date"])
    assert list(moved["profit_abs"]) == list(stock["profit_abs"])
    assert (moved["trade_duration"] <= stock["trade_duration"]).all()
    assert dt_now() > moved["open_date"].max()
