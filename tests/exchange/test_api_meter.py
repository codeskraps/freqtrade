# exchange.api_meter: the exchange's rate-limit use per minute.
import logging
from datetime import UTC, datetime
from unittest.mock import MagicMock

import ccxt
import pytest

from freqtrade.exceptions import ConfigurationError
from freqtrade.exchange.api_meter import ApiCost, ApiMeter
from freqtrade.util import dt_ts
from tests.conftest import get_patched_exchange, log_has_re


M5 = 300_000
H1 = 3_600_000


def test_api_meter_logs_each_minute(caplog) -> None:
    caplog.set_level(logging.INFO)
    meter = ApiMeter("Hyperliquid", 1200)
    meter.add(ApiCost("orderStatus", 2), now=60.0)
    meter.add(ApiCost("orderStatus", 2), now=61.0)
    meter.add(ApiCost("order", 1, requests=3), now=62.0)
    meter.add(ApiCost("cancel", 1, cancels=2), now=119.0)
    meter.add(None, now=119.5)
    assert not log_has_re(r"API meter", caplog)

    meter.add(ApiCost("order", 1, requests=1), now=125.0)
    assert log_has_re(
        r"API meter Hyperliquid 00:01 UTC: IP weight 6 of 1200, address requests 3, "
        r"cancels 2 \(since start: 3 requests, 2 cancels\)\. "
        r"Weight by request: orderStatus 4, order 1, cancel 1\.",
        caplog,
    )

    caplog.clear()
    meter.add(ApiCost("l2Book", 2), now=300.0)
    assert log_has_re(
        r"API meter Hyperliquid 00:02 UTC: IP weight 1 of 1200, address requests 1, "
        r"cancels 0 \(since start: 4 requests, 2 cancels\)\. Weight by request: order 1\.",
        caplog,
    )


def test_api_meter_counts_signed_requests() -> None:
    api = ccxt.hyperliquid()
    meter = ApiMeter("Hyperliquid")
    seen = []

    def cost_of(path, params):
        seen.append((path, params.get("type")))
        return ApiCost(path, 3)

    meter.wrap_sign(api, cost_of)
    request = api.sign("info", ["public"], "POST", {"type": "l2Book", "coin": "ETH"})

    assert '"l2Book"' in request["body"]
    assert seen == [("info", "l2Book")]
    assert meter._weight == {"info": 3}


def test_api_meter_never_breaks_a_request(caplog) -> None:
    api = ccxt.hyperliquid()
    meter = ApiMeter("Hyperliquid")
    meter.wrap_sign(api, MagicMock(side_effect=ValueError("bad")))

    request = api.sign("info", ["public"], "POST", {"type": "allMids"})

    assert '"allMids"' in request["body"]
    assert log_has_re(r"API meter: could not count a request", caplog)


@pytest.mark.parametrize(
    "path,params,expected",
    [
        ("info", {"type": "l2Book"}, ApiCost("l2Book", 2)),
        ("info", {"type": "orderStatus"}, ApiCost("orderStatus", 2)),
        ("info", {"type": "frontendOpenOrders"}, ApiCost("frontendOpenOrders", 20)),
        ("info", {"type": "candleSnapshot"}, ApiCost("candleSnapshot", 20)),
        # Candles returned, from the time range asked: one more weight per 60, at most 5000
        (
            "info",
            {
                "type": "candleSnapshot",
                "req": {"interval": "5m", "startTime": 0, "endTime": 3 * M5},
            },
            ApiCost("candleSnapshot", 20),
        ),
        (
            "info",
            {
                "type": "candleSnapshot",
                "req": {"interval": "1h", "startTime": 0, "endTime": 119 * H1},
            },
            ApiCost("candleSnapshot", 22),
        ),
        (
            "info",
            {
                "type": "candleSnapshot",
                "req": {"interval": "5m", "startTime": 0, "endTime": 4999 * M5},
            },
            ApiCost("candleSnapshot", 103),
        ),
        (
            "info",
            {
                "type": "candleSnapshot",
                "req": {"interval": "1d", "startTime": 0, "endTime": 10**13},
            },
            ApiCost("candleSnapshot", 103),
        ),
        (
            "info",
            {"type": "candleSnapshot", "req": {"interval": "x"}},
            ApiCost("candleSnapshot", 20),
        ),
        # Funding rates, one an hour: one more weight per 20, at most 500
        (
            "info",
            {"type": "fundingHistory", "coin": "ETH", "startTime": 0, "endTime": 39 * H1},
            ApiCost("fundingHistory", 22),
        ),
        ("info", {"type": "fundingHistory", "startTime": 0}, ApiCost("fundingHistory", 45)),
        ("info", {"type": "userRole"}, ApiCost("userRole", 60)),
        (
            "exchange",
            {"action": {"type": "order", "orders": [{}, {}]}},
            ApiCost("order", 1, requests=2),
        ),
        (
            "exchange",
            {"action": {"type": "order", "orders": [{}] * 45}},
            ApiCost("order", 2, requests=45),
        ),
        (
            "exchange",
            {"action": {"type": "cancel", "cancels": [{}] * 3}},
            ApiCost("cancel", 1, cancels=3),
        ),
        (
            "exchange",
            {"action": {"type": "cancelByCloid", "cancels": [{}]}},
            ApiCost("cancelByCloid", 1, cancels=1),
        ),
        (
            "exchange",
            {"action": {"type": "batchModify", "modifies": [{}] * 2}},
            ApiCost("batchModify", 1, requests=2),
        ),
        (
            "exchange",
            {"action": {"type": "updateLeverage", "asset": 1}},
            ApiCost("updateLeverage", 1, requests=1),
        ),
    ],
)
def test_hyperliquid_api_request_cost(mocker, default_conf_usdt, path, params, expected) -> None:
    exchange = get_patched_exchange(mocker, default_conf_usdt, exchange="hyperliquid")
    assert exchange._api_request_cost(path, params) == expected


def test_hyperliquid_cost_of_ccxt_history_requests(mocker, default_conf_usdt, time_machine) -> None:
    # The request bodies ccxt builds for candles and funding rates, as the meter sees them
    time_machine.move_to(datetime(2026, 12, 11, 12, 35, 5, tzinfo=UTC))
    exchange = get_patched_exchange(mocker, default_conf_usdt, exchange="hyperliquid")
    api = ccxt.hyperliquid()
    mocker.patch.object(api, "load_markets")
    mocker.patch.object(api, "market", return_value={"swap": True, "baseName": "ETH", "id": "ETH"})
    mocker.patch.object(api, "fetch", return_value=[])
    meter = ApiMeter("Hyperliquid")
    meter.wrap_sign(api, exchange._api_request_cost)

    api.fetch_ohlcv("ETH/USDC:USDC", "5m", limit=5000)
    api.fetch_ohlcv("ETH/USDC:USDC", "5m", limit=4)
    api.fetch_funding_rate_history("ETH/USDC:USDC", since=dt_ts() - 40 * H1)

    assert meter._weight == {"candleSnapshot": 103 + 20, "fundingHistory": 22}


def test_api_meter_off(mocker, default_conf_usdt) -> None:
    exchange = get_patched_exchange(mocker, default_conf_usdt, exchange="hyperliquid")
    assert exchange._api_meter is None
    exchange._meter_dry_run("fetch_order")


def _metered_hyperliquid(mocker, conf, trading_mode: str):
    conf["exchange"]["api_meter"] = True
    if trading_mode == "futures":
        conf["trading_mode"] = "futures"
        conf["margin_mode"] = "isolated"
    exchange = get_patched_exchange(mocker, conf, exchange="hyperliquid")
    mocker.patch.object(exchange, "price_to_precision", side_effect=lambda pair, rate, **kw: rate)
    mocker.patch.object(exchange, "create_dry_run_order", return_value={"id": "dry"})
    return exchange


@pytest.mark.parametrize(
    "trading_mode,reduce_only,kinds,requests",
    [
        ("futures", False, {"order": 1, "updateLeverage": 1}, 2),
        ("futures", True, {"order": 1}, 1),
        ("spot", False, {"order": 1}, 1),
    ],
)
def test_api_meter_dry_run_create_order(
    mocker, default_conf_usdt, trading_mode, reduce_only, kinds, requests
) -> None:
    exchange = _metered_hyperliquid(mocker, default_conf_usdt, trading_mode)
    assert exchange._api_meter is not None

    exchange.create_order(
        pair="ETH/USDC:USDC",
        ordertype="limit",
        side="buy",
        amount=1,
        rate=2000,
        leverage=1,
        reduceOnly=reduce_only,
    )

    assert exchange._api_meter._weight == kinds
    assert exchange._api_meter._requests == requests
    assert exchange._api_meter._cancels == 0


def test_api_meter_dry_run_fetch_and_cancel(mocker, default_conf_usdt) -> None:
    exchange = _metered_hyperliquid(mocker, default_conf_usdt, "futures")
    mocker.patch.object(exchange, "_get_configured_hip3_dexes", return_value=["xyz"])
    order = {
        "id": "o1",
        "status": "open",
        "amount": 1.0,
        "filled": 0.0,
        "remaining": 1.0,
        "average": None,
    }
    exchange._dry_run_open_orders = {"o1": order}
    mocker.patch.object(exchange, "fetch_dry_run_order", side_effect=lambda i: dict(order))
    meter = exchange._api_meter
    assert meter is not None

    exchange.fetch_order("o1", "ETH/USDC:USDC")
    assert meter._weight == {"orderStatus": 2}

    exchange.cancel_order("o1", "ETH/USDC:USDC")
    assert meter._weight == {"orderStatus": 4, "cancel": 1}
    assert meter._cancels == 1
    assert meter._requests == 0

    exchange.fetch_open_orders_all()
    assert meter._weight["frontendOpenOrders"] == 40  # main dex and xyz
    # The dry-run fill checks inside fetch_open_orders_all are not exchange calls
    assert meter._weight["orderStatus"] == 4


def test_api_meter_live_wraps_both_ccxt_instances(mocker, default_conf_usdt) -> None:
    default_conf_usdt["dry_run"] = False
    default_conf_usdt["exchange"]["api_meter"] = True
    sync_api, async_api = ccxt.hyperliquid(), MagicMock()
    async_sign = async_api.sign
    mocker.patch(
        "freqtrade.exchange.exchange.Exchange._init_ccxt", side_effect=[sync_api, async_api]
    )
    mocker.patch("freqtrade.exchange.exchange.Exchange.reload_markets")
    mocker.patch("freqtrade.exchange.exchange.Exchange.validate_config")
    mocker.patch("freqtrade.exchange.exchange.Exchange.validate_timeframes")
    mocker.patch("freqtrade.exchange.exchange.Exchange._load_async_markets")
    mocker.patch("freqtrade.exchange.hyperliquid.Hyperliquid.additional_exchange_init")
    from freqtrade.exchange import Hyperliquid

    exchange = Hyperliquid(default_conf_usdt)
    meter = exchange._api_meter
    assert meter is not None

    sync_api.sign("exchange", ["private"], "POST", {"action": {"type": "order", "orders": [{}]}})
    async_api.sign("info", ["public"], "POST", {"type": "clearinghouseState"})

    assert meter._weight == {"order": 1, "clearinghouseState": 2}
    assert meter._requests == 1
    async_sign.assert_called_once()


@pytest.mark.parametrize(
    "exchange_name,setting,raises",
    [("binance", True, True), ("binance", False, False), ("hyperliquid", True, False)],
)
def test_validate_api_meter(mocker, default_conf_usdt, exchange_name, setting, raises) -> None:
    exchange = get_patched_exchange(mocker, default_conf_usdt, exchange=exchange_name)
    conf = {"api_meter": setting}
    if raises:
        with pytest.raises(ConfigurationError, match="api_meter is not supported"):
            exchange.validate_api_meter(conf)
    else:
        exchange.validate_api_meter(conf)
