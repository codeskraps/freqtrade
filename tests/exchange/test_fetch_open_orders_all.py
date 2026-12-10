# fetch_open_orders_all: the open orders of all pairs at once (exchange.poll_open_orders).
from unittest.mock import MagicMock

import pytest

from freqtrade.exceptions import ConfigurationError
from tests.conftest import EXMS, get_patched_exchange
from tests.exchange.test_exchange import ccxt_exceptionhandlers


def _open(order_id: str, pair: str = "ETH/USDT:USDT") -> dict:
    return {
        "id": order_id,
        "symbol": pair,
        "status": "open",
        "side": "buy",
        "type": "limit",
        "price": 2.0,
        "amount": 10.0,
        "filled": 0.0,
        "remaining": 10.0,
    }


def test_fetch_open_orders_all(mocker, default_conf_usdt) -> None:
    default_conf_usdt["dry_run"] = False
    api_mock = MagicMock()
    api_mock.fetch_open_orders = MagicMock(return_value=[_open("1"), _open("2", "BTC/USDT")])
    exchange = get_patched_exchange(mocker, default_conf_usdt, api_mock)

    orders = exchange.fetch_open_orders_all()

    assert list(orders) == ["1", "2"]
    assert orders["2"]["symbol"] == "BTC/USDT"
    api_mock.fetch_open_orders.assert_called_once_with(params={})


def test_fetch_open_orders_all_hyperliquid_per_dex(mocker, default_conf_usdt) -> None:
    default_conf_usdt["dry_run"] = False
    api_mock = MagicMock()
    api_mock.fetch_open_orders = MagicMock(
        side_effect=[[_open("1")], [_open("2", "XYZ-XYZ100/USDC:USDC")]]
    )
    exchange = get_patched_exchange(mocker, default_conf_usdt, api_mock, exchange="hyperliquid")
    mocker.patch.object(exchange, "_get_configured_hip3_dexes", return_value=["xyz"])

    orders = exchange.fetch_open_orders_all()

    assert list(orders) == ["1", "2"]
    assert [c.kwargs["params"] for c in api_mock.fetch_open_orders.mock_calls] == [
        {},
        {"dex": "xyz"},
    ]


def test_fetch_open_orders_all_dry_run(mocker, default_conf_usdt) -> None:
    exchange = get_patched_exchange(mocker, default_conf_usdt)
    exchange._dry_run_open_orders = {
        "open": _open("open"),
        "fills": _open("fills"),
        "done": {**_open("done"), "status": "closed"},
    }

    def check_fill(order, *args, **kwargs):
        if order["id"] == "fills":
            order["status"] = "closed"
        return order

    check = mocker.patch(f"{EXMS}.check_dry_limit_order_filled", side_effect=check_fill)

    orders = exchange.fetch_open_orders_all()

    assert list(orders) == ["open"]
    assert check.call_count == 2  # each open dry-run order is checked for a fill


def test_fetch_open_orders_all_exceptions(mocker, default_conf_usdt) -> None:
    default_conf_usdt["dry_run"] = False
    api_mock = MagicMock()
    ccxt_exceptionhandlers(
        mocker,
        default_conf_usdt,
        api_mock,
        "binance",
        "fetch_open_orders_all",
        "fetch_open_orders",
    )


@pytest.mark.parametrize(
    "exchange_name,poll,supported",
    [("hyperliquid", True, True), ("binance", True, False), ("binance", False, True)],
)
def test_validate_poll_open_orders(
    mocker, default_conf_usdt, exchange_name, poll, supported
) -> None:
    exchange = get_patched_exchange(mocker, default_conf_usdt, exchange=exchange_name)
    mocker.patch(f"{EXMS}.exchange_has", return_value=True)
    conf = {"poll_open_orders": poll}
    if supported:
        exchange.validate_poll_open_orders(conf)
    else:
        with pytest.raises(ConfigurationError, match="poll_open_orders is not supported"):
            exchange.validate_poll_open_orders(conf)
