# exchange.fetch_order_open_fallback: an order the exchange does not find by its id is looked
# for in the open orders of all pairs before fetch_order retries.
from unittest.mock import MagicMock

import ccxt
import pytest

from freqtrade.exceptions import ConfigurationError, RetryableOrderError
from tests.conftest import EXMS, get_patched_exchange
from tests.exchange.test_fetch_open_orders_all import _open as _open_order


def _open(order_id: str, pair: str = "ETH/USDT:USDT") -> dict:
    return {**_open_order(order_id, pair), "average": None, "timestamp": 1796968840049}


def _exchange(mocker, conf, fallback: bool, open_orders):
    conf["dry_run"] = False
    conf["exchange"]["fetch_order_open_fallback"] = fallback
    api_mock = MagicMock()
    api_mock.fetch_order = MagicMock(side_effect=ccxt.OrderNotFound('{"status":"unknownOid"}'))
    api_mock.fetch_open_orders = MagicMock(**open_orders)
    mocker.patch(f"{EXMS}.exchange_has", return_value=True)
    mocker.patch("freqtrade.exchange.common.time.sleep")
    exchange = get_patched_exchange(mocker, conf, api_mock, exchange="hyperliquid")
    return exchange, api_mock


def test_fetch_order_open_fallback_finds_open_order(mocker, default_conf_usdt, caplog) -> None:
    exchange, api_mock = _exchange(
        mocker,
        default_conf_usdt,
        True,
        {"return_value": [_open("111", "HYPE/USDC:USDC"), _open("222")]},
    )

    order = exchange.fetch_order("111", "HYPE/USDC:USDC")

    assert order["id"] == "111"
    assert order["status"] == "open"
    assert api_mock.fetch_order.call_count == 1  # no retries
    assert api_mock.fetch_open_orders.call_count == 1
    assert "Order 111 not found by its id, found in the open orders." in caplog.text


def test_fetch_order_open_fallback_not_open_retries(mocker, default_conf_usdt) -> None:
    exchange, api_mock = _exchange(mocker, default_conf_usdt, True, {"return_value": [_open("2")]})

    with pytest.raises(RetryableOrderError, match="Order not found"):
        exchange.fetch_order("111", "HYPE/USDC:USDC")

    # Each attempt looks in the open orders, then retries as without the setting
    assert api_mock.fetch_order.call_count == 6
    assert api_mock.fetch_open_orders.call_count == 6


def test_fetch_order_open_fallback_list_fails(mocker, default_conf_usdt, caplog) -> None:
    exchange, api_mock = _exchange(
        mocker,
        default_conf_usdt,
        True,
        {"side_effect": ccxt.NetworkError("timeout")},
    )

    with pytest.raises(RetryableOrderError, match="Order not found"):
        exchange.fetch_order("111", "HYPE/USDC:USDC")

    assert api_mock.fetch_order.call_count == 6
    assert "Could not look for order 111 in the open orders" in caplog.text


def test_fetch_order_open_fallback_off(mocker, default_conf_usdt) -> None:
    exchange, api_mock = _exchange(
        mocker, default_conf_usdt, False, {"return_value": [_open("111", "HYPE/USDC:USDC")]}
    )

    with pytest.raises(RetryableOrderError, match="Order not found"):
        exchange.fetch_order("111", "HYPE/USDC:USDC")

    assert api_mock.fetch_order.call_count == 6
    api_mock.fetch_open_orders.assert_not_called()


@pytest.mark.parametrize(
    "exchange_name,fallback,supported",
    [("hyperliquid", True, True), ("binance", True, False), ("binance", False, True)],
)
def test_validate_fetch_order_open_fallback(
    mocker, default_conf_usdt, exchange_name, fallback, supported
) -> None:
    exchange = get_patched_exchange(mocker, default_conf_usdt, exchange=exchange_name)
    mocker.patch(f"{EXMS}.exchange_has", return_value=True)
    conf = {"fetch_order_open_fallback": fallback}
    if supported:
        exchange.validate_poll_open_orders(conf)
    else:
        with pytest.raises(ConfigurationError, match="fetch_order_open_fallback is not supported"):
            exchange.validate_poll_open_orders(conf)
