# adjust_isolated_margin: a strategy adds margin to (or removes it from) isolated futures positions.
import json
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import ccxt
import pandas as pd
import pytest

from freqtrade.exceptions import (
    InsufficientFundsError,
    InvalidOrderException,
    OperationalException,
    TemporaryError,
)
from freqtrade.leverage.liquidation_price import removable_isolated_margin
from freqtrade.optimize.backtesting import Backtesting
from freqtrade.persistence import LocalTrade, Trade
from freqtrade.resolvers import StrategyResolver
from freqtrade.util import dt_now
from tests.conftest import (
    EXMS,
    get_patched_exchange,
    get_patched_freqtradebot,
    log_has_re,
    patch_exchange,
)
from tests.exchange.test_hyperliquid import markets_hip3  # noqa: F401


def _futures(conf: dict) -> dict:
    conf.update({"trading_mode": "futures", "margin_mode": "isolated", "dry_run_wallet": 1000.0})
    conf["exchange"]["pair_whitelist"] = ["ETH/USDT:USDT"]
    return conf


def _liq(**kw) -> float:
    """Simple isolated liquidation price: the margin covers the move down to it (long)."""
    return kw["open_rate"] - kw["wallet_balance"] / kw["amount"]


def _trade(cls=Trade):
    return cls(
        pair="ETH/USDT:USDT",
        stake_amount=60.0,  # 300 position at 5x
        amount=30.0,
        open_rate=10.0,
        open_date=dt_now() - timedelta(hours=1),
        fee_open=0.0005,
        fee_close=0.0005,
        exchange="binance",
        is_open=True,
        leverage=5.0,
        trading_mode="futures",
        liquidation_price=8.0,
    )


# ---------------------------------------------------------------- strategy


def test_strategy_detects_the_callback(default_conf):
    strategy = StrategyResolver.load_strategy(default_conf)
    assert not strategy.ft_adjusts_isolated_margin
    strategy.adjust_isolated_margin = MagicMock(return_value=None)
    assert strategy.ft_adjusts_isolated_margin


@pytest.mark.parametrize(
    "returned,max_add,max_remove,expected",
    [
        (None, 100.0, 50.0, 0.0),
        (0, 100.0, 50.0, 0.0),
        (float("nan"), 100.0, 50.0, 0.0),
        (25.0, 100.0, 50.0, 25.0),
        (250.0, 100.0, 50.0, 100.0),  # limited to the free balance
        (25.0, 0.0, 50.0, 0.0),  # nothing free: nothing added, never a removal
        (25.0, -5.0, 50.0, 0.0),
        (-10.0, 100.0, 50.0, -10.0),  # also below the original stake
        (-80.0, 100.0, 50.0, -50.0),  # limited to what can be removed
        (-10.0, 100.0, 0.0, 0.0),
        (-10.0, 100.0, -3.0, 0.0),
    ],
)
def test_adjust_isolated_margin_internal(default_conf, returned, max_add, max_remove, expected):
    strategy = StrategyResolver.load_strategy(default_conf)
    strategy.adjust_isolated_margin = MagicMock(return_value=returned)
    trade = _trade(LocalTrade)
    amount = strategy._adjust_isolated_margin_internal(
        trade, dt_now(), 10.0, 0.0, max_add, max_remove
    )
    assert amount == expected
    kwargs = strategy.adjust_isolated_margin.call_args.kwargs
    assert kwargs["liquidation_price"] == 8.0
    assert kwargs["max_add"] == max_add
    assert kwargs["max_remove"] == max_remove


def test_adjust_isolated_margin_internal_error(default_conf, caplog):
    strategy = StrategyResolver.load_strategy(default_conf)
    strategy.adjust_isolated_margin = MagicMock(side_effect=ValueError("boom"))
    trade = _trade(LocalTrade)
    assert strategy._adjust_isolated_margin_internal(trade, dt_now(), 10, 0, 1, 1) == 0


# ---------------------------------------------------------------- exchange


def test_exchange_adjust_isolated_margin(mocker, default_conf_usdt):
    _futures(default_conf_usdt)
    api = MagicMock()
    default_conf_usdt["dry_run"] = False
    exchange = get_patched_exchange(mocker, default_conf_usdt, api_mock=api)

    exchange.adjust_isolated_margin("ETH/USDT:USDT", 12.5)
    api.add_margin.assert_called_once_with("ETH/USDT:USDT", 12.5)
    exchange.adjust_isolated_margin("ETH/USDT:USDT", -4.0)
    api.reduce_margin.assert_called_once_with("ETH/USDT:USDT", 4.0)
    exchange.adjust_isolated_margin("ETH/USDT:USDT", 0.0)
    assert api.add_margin.call_count == 1

    for ccxt_error, ft_error in [
        (ccxt.InsufficientFunds, InsufficientFundsError),
        (ccxt.BadRequest, InvalidOrderException),
        (ccxt.NetworkError, TemporaryError),
        (ccxt.ExchangeError, TemporaryError),
        (ccxt.BaseError, OperationalException),
    ]:
        api.add_margin = MagicMock(side_effect=ccxt_error("nope"))
        with pytest.raises(ft_error):
            exchange.adjust_isolated_margin("ETH/USDT:USDT", 1.0)
        # Not retried: adding margin is not idempotent
        assert api.add_margin.call_count == 1


def test_exchange_adjust_isolated_margin_dry_run(mocker, default_conf_usdt):
    api = MagicMock()
    exchange = get_patched_exchange(mocker, _futures(default_conf_usdt), api_mock=api)
    exchange.adjust_isolated_margin("ETH/USDT:USDT", 12.5)
    assert api.add_margin.call_count == 0


@pytest.mark.parametrize(
    "trading_mode,margin_mode,implemented,has,used",
    [
        ("futures", "isolated", True, True, True),
        ("futures", "isolated", False, True, False),
        ("futures", "isolated", True, False, None),  # e.g. bybit in ccxt: refused
        ("futures", "cross", True, True, False),  # not used, e.g. a template strategy
        ("spot", "", True, True, False),
    ],
)
def test_uses_isolated_margin_adjustment(
    mocker, default_conf_usdt, caplog, trading_mode, margin_mode, implemented, has, used
):
    default_conf_usdt.update({"trading_mode": trading_mode, "margin_mode": margin_mode})
    exchange = get_patched_exchange(mocker, default_conf_usdt)
    mocker.patch(f"{EXMS}.exchange_has", return_value=has)
    if used is None:
        with pytest.raises(OperationalException, match=r"does not support adjusting the margin"):
            exchange.uses_isolated_margin_adjustment(implemented)
    else:
        assert exchange.uses_isolated_margin_adjustment(implemented) is used
        if implemented and not used:
            assert log_has_re(r"adjust_isolated_margin is only used in futures mode.*", caplog)


def test_hyperliquid_isolated_liquidation_uses_margin_adjustment(
    mocker,
    default_conf,
    markets_hip3,  # noqa: F811
):
    default_conf.update(
        {"trading_mode": "futures", "margin_mode": "isolated", "stake_currency": "USDC"}
    )
    api = MagicMock()
    api.load_markets = AsyncMock()
    api.markets = markets_hip3
    exchange = get_patched_exchange(
        mocker, default_conf, api, exchange="hyperliquid", mock_markets=False
    )
    args = ("ETH/USDC:USDC", 2458.5, False, 0.015, 36.864593, 1.0)
    base = exchange.dry_run_liquidation_price(*args, wallet_balance=0.0, open_trades=[])
    same = exchange.dry_run_liquidation_price(*args, wallet_balance=36.864593, open_trades=[])
    more = exchange.dry_run_liquidation_price(*args, wallet_balance=50.0, open_trades=[])
    less = exchange.dry_run_liquidation_price(*args, wallet_balance=20.0, open_trades=[])
    assert same == base
    assert more < base < less


@pytest.mark.parametrize("rate", [10.0, 9.0, 11.0])
def test_removable_isolated_margin(mocker, default_conf_usdt, rate):
    exchange = get_patched_exchange(mocker, _futures(default_conf_usdt))
    mocker.patch(f"{EXMS}.get_max_leverage", return_value=20.0)
    trade = _trade(LocalTrade)
    loss = min(trade.calc_profit(rate), 0.0)
    # 60 stake, less a loss, above the margin of 30 coins at 20x
    expected = 60.0 + loss - 30 * rate / 20
    assert removable_isolated_margin(trade, exchange, rate) == pytest.approx(expected)
    trade.margin_adjustment = 20.0
    assert removable_isolated_margin(trade, exchange, rate) == pytest.approx(expected + 20)
    trade.margin_adjustment = -200.0
    assert removable_isolated_margin(trade, exchange, rate) == 0.0
    mocker.patch(f"{EXMS}.get_max_leverage", return_value=0.0)
    assert removable_isolated_margin(trade, exchange, rate) == 0.0


# ---------------------------------------------------------------- persistence / wallet


@pytest.mark.usefixtures("init_persistence")
@pytest.mark.parametrize("use_db", [True, False])
def test_open_stakes_include_margin_adjustment(use_db):
    Trade.use_db = use_db
    Trade.reset_trades()
    try:
        trade = _trade(Trade if use_db else LocalTrade)
        trade.margin_adjustment = 15.0
        if use_db:
            Trade.session.add(trade)
            Trade.commit()
        else:
            LocalTrade.add_bt_trade(trade)
        assert Trade.total_open_trades_stakes() == 75.0
        assert trade.to_json()["margin_adjustment"] == 15.0
        assert LocalTrade.from_json(json.dumps(trade.to_json())).margin_adjustment == 15.0
    finally:
        Trade.use_db = True


# ---------------------------------------------------------------- dry-run / live bot


def _bot(mocker, conf, **kw):
    mocker.patch(f"{EXMS}.exchange_has", return_value=True)
    freqtrade = get_patched_freqtradebot(mocker, conf)
    mocker.patch(f"{EXMS}.get_rate", return_value=10.0)
    mocker.patch(f"{EXMS}.get_liquidation_price", side_effect=_liq)
    mocker.patch(f"{EXMS}.get_max_leverage", return_value=20.0)
    trade = _trade()
    Trade.session.add(trade)
    Trade.commit()
    freqtrade.wallets.update()
    return freqtrade, trade


def test_bot_adds_and_removes_margin(mocker, default_conf_usdt, caplog):
    freqtrade, trade = _bot(mocker, _futures(default_conf_usdt))
    free_before = freqtrade.wallets.get_free("USDT")
    start_before = freqtrade.wallets.get_starting_balance()
    freqtrade.strategy.adjust_isolated_margin = MagicMock(return_value=30.0)

    freqtrade.process_isolated_margin()

    assert trade.margin_adjustment == 30.0
    assert trade.liquidation_price == pytest.approx(10.0 - 90.0 / 30.0)  # 7.0, was 8.0
    assert freqtrade.wallets.get_free("USDT") == pytest.approx(free_before - 30.0)
    # Added margin is in use, not lost: the starting balance does not move
    assert freqtrade.wallets.get_starting_balance() == pytest.approx(start_before)
    kwargs = freqtrade.strategy.adjust_isolated_margin.call_args.kwargs
    assert kwargs["current_rate"] == 10.0
    assert kwargs["max_add"] == pytest.approx(free_before)
    assert kwargs["max_remove"] == pytest.approx(
        removable_isolated_margin(trade, freqtrade.exchange, 10.0) - 30.0  # asked before
    )
    assert log_has_re(r"Added 30.0 USDT margin to .*", caplog)

    # Removing the 30 again, then below the original stake: down to the 20x margin
    removable = removable_isolated_margin(trade, freqtrade.exchange, 10.0)
    freqtrade.strategy.adjust_isolated_margin = MagicMock(return_value=-1000.0)
    freqtrade.process_isolated_margin()
    assert trade.margin_adjustment == pytest.approx(30.0 - removable)
    assert trade.margin_adjustment < 0
    margin = 60.0 + trade.margin_adjustment
    assert trade.liquidation_price == pytest.approx(10.0 - margin / 30.0)
    assert trade.liquidation_price > 8.0
    assert freqtrade.wallets.get_free("USDT") == pytest.approx(free_before - 30.0 + removable)
    assert freqtrade.wallets.get_starting_balance() == pytest.approx(start_before)
    assert log_has_re(r"Removed .* USDT margin from .*", caplog)
    assert removable_isolated_margin(trade, freqtrade.exchange, 10.0) == pytest.approx(0.0)


def test_bot_margin_exchange_refuses(mocker, default_conf_usdt, caplog):
    freqtrade, trade = _bot(mocker, _futures(default_conf_usdt))
    freqtrade.strategy.adjust_isolated_margin = MagicMock(return_value=30.0)
    mocker.patch(f"{EXMS}.adjust_isolated_margin", side_effect=InsufficientFundsError("no money"))

    freqtrade.process_isolated_margin()

    assert trade.margin_adjustment == 0.0
    assert trade.liquidation_price == 8.0
    assert log_has_re(r"Unable to adjust the margin of ETH/USDT:USDT: no money", caplog)


@pytest.mark.parametrize("implements", [False, True])
def test_process_calls_margin_only_with_callback(mocker, default_conf_usdt, implements):
    from freqtrade.strategy import IStrategy

    mocker.patch.object(
        IStrategy,
        "ft_adjusts_isolated_margin",
        new_callable=lambda: property(lambda s: implements),
    )
    freqtrade, _ = _bot(mocker, _futures(default_conf_usdt))
    mocker.patch.object(freqtrade, "enter_positions")
    process = mocker.patch.object(freqtrade, "process_isolated_margin")
    freqtrade.process()
    assert process.called is implements


def test_bot_refuses_callback_without_exchange_support(mocker, default_conf_usdt):
    from freqtrade.strategy import IStrategy

    mocker.patch.object(
        IStrategy, "ft_adjusts_isolated_margin", new_callable=lambda: property(lambda s: True)
    )
    mocker.patch(f"{EXMS}.exchange_has", return_value=False)
    with pytest.raises(OperationalException, match=r"does not support adjusting the margin"):
        get_patched_freqtradebot(mocker, _futures(default_conf_usdt))


# ---------------------------------------------------------------- backtesting


def test_backtest_margin_moves_liquidation(mocker, default_conf_usdt, fee):
    default_conf_usdt["use_exit_signal"] = False
    mocker.patch(f"{EXMS}.get_fee", fee)
    mocker.patch(f"{EXMS}.get_min_pair_stake_amount", return_value=0.00001)
    mocker.patch(f"{EXMS}.get_max_pair_stake_amount", return_value=float("inf"))
    mocker.patch(f"{EXMS}.get_max_leverage", return_value=100)
    mocker.patch(f"{EXMS}.exchange_has", return_value=True)
    mocker.patch(f"{EXMS}.get_liquidation_price", side_effect=_liq)
    patch_exchange(mocker)
    default_conf_usdt["stake_amount"] = 60
    backtesting = Backtesting(_futures(default_conf_usdt))
    backtesting._set_strategy(backtesting.strategylist[0])
    try:
        mocker.patch("freqtrade.optimize.backtesting.Backtesting._run_funding_fees")
        row = [
            pd.Timestamp(year=2020, month=1, day=1, hour=5, minute=0),
            10.0,  # Open
            10.2,  # High
            9.9,  # Low
            10.1,  # Close
            1,  # enter_long
            0,  # exit_long
            0,  # enter_short
            0,  # exit_short
            "",  # Long Signal Name
            "",  # Short Signal Name
            "",  # Exit Signal Name
        ]
        backtesting.strategy.leverage = MagicMock(return_value=5.0)
        trade = backtesting._enter_trade("ETH/USDT:USDT", row=row, direction="long")
        assert trade is not None and trade.has_open_position
        backtesting.wallets.update()
        liq_before = trade.liquidation_price
        free_before = backtesting.wallets.get_free("USDT")

        backtesting.strategy.adjust_isolated_margin = MagicMock(return_value=40.0)
        backtesting._check_isolated_margin_for_candle(trade, tuple(row), row[0])

        assert trade.margin_adjustment == 40.0
        assert trade.liquidation_price < liq_before
        assert backtesting.wallets.get_free("USDT") == pytest.approx(free_before - 40.0)
        assert backtesting.strategy.adjust_isolated_margin.call_args.kwargs["current_rate"] == 10

        # An add that filled below open in this candle: the rate is its price, not open
        trade = backtesting._enter_trade(
            "ETH/USDT:USDT", row, "long", 60, trade, requested_rate=9.9, requested_stake=60
        )
        assert trade.nr_of_successful_entries == 2
        backtesting._check_isolated_margin_for_candle(trade, tuple(row), row[0])
        assert backtesting.strategy.adjust_isolated_margin.call_args.kwargs["current_rate"] == 9.9
    finally:
        Backtesting.cleanup()
