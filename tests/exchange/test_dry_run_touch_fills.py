"""Dry-run limit orders that fill when a candle since they were placed reached their price."""

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from pandas import DataFrame

from freqtrade.enums import CandleType
from freqtrade.util.datetime_helpers import dt_ts
from tests.conftest import EXMS, get_patched_exchange


T0 = datetime(2026, 12, 23, 14, 25, tzinfo=UTC)  # a 5m candle open
M5 = 5 * 60 * 1000


def _exchange(mocker, default_conf, touch=True):
    default_conf["dry_run"] = True
    default_conf["timeframe"] = "5m"
    default_conf["exchange"]["dry_run_touch_fills"] = touch
    exchange = get_patched_exchange(mocker, default_conf)
    mocker.patch(f"{EXMS}._dry_is_price_crossed", return_value=False)
    mocker.patch(f"{EXMS}.get_fee", return_value=0.0002)
    return exchange


def _klines(exchange, pair, rows):
    """rows: (candle open ms, high, low)."""
    df = DataFrame(
        {
            "date": [datetime.fromtimestamp(t / 1000, tz=UTC) for t, _, _ in rows],
            "open": [h for _, h, _ in rows],
            "high": [h for _, h, _ in rows],
            "low": [low for _, _, low in rows],
            "close": [low for _, _, low in rows],
            "volume": [1.0 for _ in rows],
        }
    )
    exchange._klines[(pair, "5m", CandleType.get_default(exchange.trading_mode))] = df


def _ws(exchange, pair, rows):
    ws = MagicMock()
    ws._klines_watching = {(pair, "5m", CandleType.get_default(exchange.trading_mode))}
    ws.ohlcvs.return_value = [[t, h, h, low, low, 1.0] for t, h, low in rows]
    exchange._exchange_ws = ws
    return ws


def _order(side="buy", price=91.464, ref=None, ts=None):
    order = {
        "id": "dry_run_x",
        "symbol": "ETH/USDT",
        "status": "open",
        "type": "limit",
        "side": side,
        "price": price,
        "average": price,
        "amount": 1.0,
        "filled": 0.0,
        "remaining": 1.0,
        "cost": price,
        "fee": None,
        "timestamp": ts if ts is not None else dt_ts(T0) + 60_000,
    }
    if ref is not None:
        order["ft_touch_ref"] = ref
    return order


@pytest.mark.parametrize(
    "low,status",
    [(90.76, "closed"), (91.464, "closed"), (91.5, "open")],
)
def test_later_candle_low_fills_a_buy(mocker, default_conf, low, status):
    exchange = _exchange(mocker, default_conf)
    t = dt_ts(T0)
    _klines(exchange, "ETH/USDT", [(t - M5, 93.0, 89.0), (t, 93.0, 92.0), (t + M5, 92.0, low)])
    order = exchange.check_dry_limit_order_filled(_order(ref={"t": t, "h": 93.0, "l": 92.0}))
    assert order["status"] == status
    if status == "closed":
        assert order["filled"] == 1.0
        assert order["average"] == 91.464  # at the limit, as a resting order fills
        assert order["fee"]["rate"] == 0.0002


def test_candles_before_the_order_do_not_fill(mocker, default_conf):
    exchange = _exchange(mocker, default_conf)
    t = dt_ts(T0)
    _klines(exchange, "ETH/USDT", [(t - M5, 93.0, 89.0)])
    assert exchange.check_dry_limit_order_filled(_order(ref={"t": t}))["status"] == "open"


@pytest.mark.parametrize(
    "ref_low,low,status",
    [
        (92.0, 91.0, "closed"),  # a new low below the limit after the order went in
        (91.0, 91.0, "open"),  # the candle's low was already there before
        (92.0, 91.6, "open"),  # a new low, but not down to the limit
    ],
)
def test_order_candle_counts_only_a_new_low(mocker, default_conf, ref_low, low, status):
    exchange = _exchange(mocker, default_conf)
    t = dt_ts(T0)
    _ws(exchange, "ETH/USDT", [(t, 93.0, low)])
    order = _order(ref={"t": t, "h": 93.0, "l": ref_low})
    assert exchange.check_dry_limit_order_filled(order)["status"] == status


def test_order_candle_without_its_low_is_skipped(mocker, default_conf):
    exchange = _exchange(mocker, default_conf)
    t = dt_ts(T0)
    _ws(exchange, "ETH/USDT", [(t, 93.0, 85.0)])
    assert exchange.check_dry_limit_order_filled(_order(ref={"t": t}))["status"] == "open"


@pytest.mark.parametrize("high,status", [(95.5, "closed"), (94.9, "open")])
def test_sell_fills_on_a_high(mocker, default_conf, high, status):
    exchange = _exchange(mocker, default_conf)
    t = dt_ts(T0)
    _klines(exchange, "ETH/USDT", [(t, 94.0, 93.0), (t + M5, high, 93.0)])
    order = _order(side="sell", price=95.0, ref={"t": t, "h": 94.0, "l": 93.0})
    assert exchange.check_dry_limit_order_filled(order)["status"] == status


def test_websocket_candle_adds_the_forming_candle(mocker, default_conf):
    exchange = _exchange(mocker, default_conf)
    t = dt_ts(T0)
    _klines(exchange, "ETH/USDT", [(t, 93.0, 92.0)])
    ws = _ws(exchange, "ETH/USDT", [(t + M5, 92.5, 91.2)])
    order = exchange.check_dry_limit_order_filled(_order(ref={"t": t, "h": 93.0, "l": 92.0}))
    assert order["status"] == "closed"
    # A pair the websocket does not watch is not read from it.
    ws._klines_watching = set()
    order = exchange.check_dry_limit_order_filled(_order(ref={"t": t, "h": 93.0, "l": 92.0}))
    assert order["status"] == "open"


def test_order_without_reference_watches_from_the_next_candle(mocker, default_conf):
    exchange = _exchange(mocker, default_conf)
    t = dt_ts(T0)
    _klines(exchange, "ETH/USDT", [(t, 93.0, 85.0)])
    order = _order(ts=t + 60_000)  # rebuilt from the database: no ft_touch_ref
    assert exchange.check_dry_limit_order_filled(order)["status"] == "open"
    _klines(exchange, "ETH/USDT", [(t, 93.0, 85.0), (t + M5, 92.0, 91.0)])
    assert exchange.check_dry_limit_order_filled(_order(ts=t + 60_000))["status"] == "closed"


def test_setting_off_and_immediate_check_do_not_use_candles(mocker, default_conf):
    t = dt_ts(T0)
    exchange = _exchange(mocker, default_conf, touch=False)
    _klines(exchange, "ETH/USDT", [(t + M5, 92.0, 80.0)])
    assert exchange.check_dry_limit_order_filled(_order(ref={"t": t}))["status"] == "open"

    exchange = _exchange(mocker, default_conf)
    _klines(exchange, "ETH/USDT", [(t + M5, 92.0, 80.0)])
    order = exchange.check_dry_limit_order_filled(_order(ref={"t": t}), immediate=True)
    assert order["status"] == "open"


def test_create_dry_run_order_records_the_forming_candle(mocker, default_conf, time_machine):
    exchange = _exchange(mocker, default_conf)
    mocker.patch(f"{EXMS}.exchange_has", return_value=False)
    time_machine.move_to(datetime(2026, 12, 23, 14, 27, 30, tzinfo=UTC), tick=False)
    t = dt_ts(T0)
    _ws(exchange, "ETH/USDT", [(t - M5, 94.0, 90.0), (t, 93.0, 92.0)])
    order = exchange.create_dry_run_order(
        pair="ETH/USDT", ordertype="limit", side="buy", amount=1, rate=91.464, leverage=1.0
    )
    assert order["ft_touch_ref"] == {"t": t, "h": 93.0, "l": 92.0}
    stop = exchange.create_dry_run_order(
        pair="ETH/USDT",
        ordertype="limit",
        side="sell",
        amount=1,
        rate=80.0,
        leverage=1.0,
        stop_loss=True,
    )
    assert "ft_touch_ref" not in stop

    off = _exchange(mocker, default_conf, touch=False)
    order = off.create_dry_run_order(
        pair="ETH/USDT", ordertype="limit", side="buy", amount=1, rate=91.464, leverage=1.0
    )
    assert "ft_touch_ref" not in order
