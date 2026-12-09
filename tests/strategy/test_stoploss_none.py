# Strategies without a stoploss (stoploss = None).
from copy import deepcopy
from datetime import timedelta
from unittest.mock import MagicMock, PropertyMock

import pytest

from freqtrade.configuration import TimeRange
from freqtrade.configuration.config_validation import validate_config_consistency
from freqtrade.data import history
from freqtrade.data.history import get_timerange
from freqtrade.enums import ExitType, RunMode
from freqtrade.exceptions import ConfigurationError
from freqtrade.optimize.backtesting import Backtesting
from freqtrade.persistence import Order, Trade
from freqtrade.persistence.models import init_db
from freqtrade.resolvers import StrategyResolver
from freqtrade.strategy.interface import ExitCheckTuple
from freqtrade.util import dt_now
from tests.conftest import EXMS, get_patched_exchange, patch_exchange


def _trade(fee, is_short=False, liq=None) -> Trade:
    return Trade(
        pair="ETH/BTC",
        stake_amount=0.01,
        amount=1,
        open_date=dt_now() - timedelta(hours=1),
        fee_open=fee.return_value,
        fee_close=fee.return_value,
        exchange="binance",
        open_rate=1,
        is_short=is_short,
        leverage=1.0,
        liquidation_price=liq,
        price_precision=4,
        precision_mode=2,
        precision_mode_price=2,
    )


def _no_stop_strategy(default_conf):
    strategy = StrategyResolver.load_strategy(default_conf)
    strategy.stoploss = None
    strategy.trailing_stop = False
    strategy.use_custom_stoploss = False
    return strategy


def _check(strategy, trade, rate):
    return strategy.ft_stoploss_reached(
        current_rate=rate,
        trade=trade,
        current_time=dt_now(),
        current_profit=trade.calc_profit_ratio(rate),
        force_stoploss=0,
    )


def test_strategy_stoploss_none_normalize(default_conf):
    strategy = StrategyResolver.load_strategy(default_conf)
    strategy.stoploss = None
    StrategyResolver._normalize_attributes(strategy)
    assert strategy.stoploss is None
    StrategyResolver._strategy_sanity_validations(strategy)

    # The configuration shows it as None (other None attributes are not copied)
    config = {}
    StrategyResolver._override_attribute_helper(strategy, config, "stoploss", None)
    assert config["stoploss"] is None
    assert strategy.stoploss is None


NO_STOP_STRATEGY = """
from freqtrade.strategy import IStrategy


class NoStopStrategy(IStrategy):
    INTERFACE_VERSION = 3
    minimal_roi = {"0": 0.1}
    stoploss = None
    timeframe = "5m"

    def populate_indicators(self, dataframe, metadata):
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        return dataframe

    def populate_exit_trend(self, dataframe, metadata):
        return dataframe
"""


@pytest.mark.parametrize("runmode", [RunMode.DRY_RUN, RunMode.LIVE, RunMode.BACKTEST])
def test_strategy_stoploss_none_passes_config_validation(default_conf, tmp_path, runmode):
    """The final config check requires stoploss: a strategy without one must still pass it."""
    (tmp_path / "no_stop_strategy.py").write_text(NO_STOP_STRATEGY)
    default_conf.update({"strategy": "NoStopStrategy", "strategy_path": str(tmp_path)})
    default_conf.pop("stoploss", None)
    default_conf["runmode"] = runmode
    strategy = StrategyResolver.load_strategy(default_conf)
    assert strategy.stoploss is None
    assert default_conf["stoploss"] is None
    validate_config_consistency(default_conf)

    # A stoploss missing from both strategy and configuration is still refused
    default_conf.pop("stoploss")
    with pytest.raises(ConfigurationError, match=r"Missing required setting\(s\): stoploss"):
        validate_config_consistency(default_conf)


def test_precision_filter_without_stoploss(mocker, default_conf):
    from freqtrade.plugins.pairlist.PrecisionFilter import PrecisionFilter

    default_conf["stoploss"] = None
    exchange = get_patched_exchange(mocker, default_conf)
    pl = PrecisionFilter(exchange, MagicMock(), default_conf, {"method": "PrecisionFilter"}, 0)
    assert not pl._enabled


def test_strategy_stoploss_none_refuses_stoploss_on_exchange(default_conf):
    strategy = StrategyResolver.load_strategy(default_conf)
    strategy.stoploss = None
    strategy.order_types = {**strategy.order_types, "stoploss_on_exchange": True}
    with pytest.raises(ImportError, match=r"stoploss_on_exchange needs a stoploss"):
        StrategyResolver._strategy_sanity_validations(strategy)


@pytest.mark.parametrize("is_short", [False, True])
def test_no_stop_never_stops_out(default_conf, fee, is_short):
    strategy = _no_stop_strategy(default_conf)
    trade = _trade(fee, is_short)
    # A 95% move against the trade does not exit it
    rate = 1.95 if is_short else 0.05
    res = _check(strategy, trade, rate)
    assert isinstance(res, ExitCheckTuple)
    assert res.exit_type == ExitType.NONE
    assert not trade.has_stop_loss
    assert not trade.stop_loss  # None (unsaved) or 0.0
    assert trade.initial_stop_loss_pct is None
    assert trade.stoploss_or_liquidation == 0.0


@pytest.mark.parametrize("is_short,liq,rate", [(False, 0.5, 0.49), (True, 1.5, 1.51)])
def test_no_stop_liquidation_still_exits(default_conf, fee, is_short, liq, rate):
    strategy = _no_stop_strategy(default_conf)
    trade = _trade(fee, is_short, liq=liq)
    assert trade.stoploss_or_liquidation == liq
    assert _check(strategy, trade, rate).exit_type == ExitType.LIQUIDATION


@pytest.mark.parametrize("is_short", [False, True])
def test_no_stop_custom_stoploss_sets_one(default_conf, fee, is_short):
    """custom_stoploss runs on trades without a stop (also shorts) and its first value sets it."""
    strategy = _no_stop_strategy(default_conf)
    strategy.use_custom_stoploss = True
    strategy.custom_stoploss = lambda **kwargs: -0.05
    trade = _trade(fee, is_short)

    assert _check(strategy, trade, 1.0).exit_type == ExitType.NONE
    assert trade.has_stop_loss
    assert trade.stop_loss == (1.05 if is_short else 0.95)
    assert trade.initial_stop_loss_pct == -0.05
    # And it is hit like any stop
    assert _check(strategy, trade, 1.06 if is_short else 0.94).exit_type == ExitType.STOP_LOSS


def test_no_stop_custom_stoploss_none_keeps_no_stop(default_conf, fee):
    strategy = _no_stop_strategy(default_conf)
    strategy.use_custom_stoploss = True
    # The default custom_stoploss returns self.stoploss (None)
    assert _check(strategy, _trade(fee), 0.05).exit_type == ExitType.NONE


def test_no_stop_entry_fills_do_not_set_one(fee):
    """Recalculating after an entry fill re-applies stop_loss_pct; without a stop it must not
    set one (stop_loss_pct 0.0 would put the stop at the entry price)."""
    trade = _trade(fee)
    trade.stop_loss_pct = 0.0
    for price in (1.0, 0.9):
        trade.orders.append(
            Order(
                ft_order_side="buy",
                ft_pair=trade.pair,
                ft_is_open=False,
                status="closed",
                symbol=trade.pair,
                order_type="limit",
                side="buy",
                price=price,
                average=price,
                filled=1,
                remaining=0,
                cost=price,
                order_date=trade.open_date,
                order_filled_date=trade.open_date,
            )
        )
        trade.recalc_trade_from_orders()
        assert not trade.has_stop_loss
    assert trade.amount == 2


def test_no_stop_json(fee):
    trade = _trade(fee)
    data = trade.to_json()
    assert data["stop_loss_abs"] is None
    assert data["stop_loss_ratio"] is None
    assert data["initial_stop_loss_ratio"] is None
    trade.adjust_stop_loss(1.0, -0.05, initial=True)
    assert trade.to_json()["stop_loss_abs"] == 0.95


def test_stoploss_reinitialization_to_none(default_conf, fee):
    init_db(default_conf["db_url"])
    placeholder = _trade(fee)
    placeholder.adjust_stop_loss(placeholder.open_rate, -0.99, initial=True)
    assert pytest.approx(placeholder.stop_loss, abs=1e-3) == 0.01
    trailed = _trade(fee)
    trailed.pair = "LTC/BTC"
    trailed.adjust_stop_loss(trailed.open_rate, -0.99, initial=True)
    trailed.adjust_stop_loss(1.5, -0.1)  # moved by a trailing / custom stop
    assert trailed.is_stop_loss_trailing
    Trade.session.add(placeholder)
    Trade.session.add(trailed)
    Trade.commit()

    Trade.stoploss_reinitialization(None)

    by_pair = {t.pair: t for t in Trade.get_open_trades()}
    t = by_pair["ETH/BTC"]
    assert not t.has_stop_loss
    assert t.stop_loss_pct is None
    assert t.initial_stop_loss_pct is None
    assert t.to_json()["stop_loss_abs"] is None
    # A stop that was moved stays
    assert pytest.approx(by_pair["LTC/BTC"].stop_loss, abs=1e-3) == 1.35

    # Nothing to do on the next start
    Trade.stoploss_reinitialization(None)
    assert not Trade.get_open_trades()[0].has_stop_loss


def test_min_stake_without_stoploss(mocker, default_conf):
    exchange = get_patched_exchange(mocker, default_conf, exchange="binance")
    markets = {
        "ETH/BTC": {
            "symbol": "ETH/BTC",
            "limits": {"cost": {"min": 10, "max": None}, "amount": {"min": None, "max": None}},
        }
    }
    mocker.patch(f"{EXMS}.markets", PropertyMock(return_value=markets))
    # Only the amount reserve (5%), as for a stoploss of 0
    assert pytest.approx(exchange.get_min_pair_stake_amount("ETH/BTC", 1, None)) == 10.5
    assert exchange.get_min_pair_stake_amount("ETH/BTC", 1, None) == (
        exchange.get_min_pair_stake_amount("ETH/BTC", 1, 0.0)
    )
    # A placeholder stoploss reserves up to 50%
    assert pytest.approx(exchange.get_min_pair_stake_amount("ETH/BTC", 1, -0.99)) == 15


def _backtest(default_conf, fee, mocker, testdatadir, stoploss):
    default_conf["use_exit_signal"] = False
    default_conf["max_open_trades"] = 10
    mocker.patch(f"{EXMS}.get_fee", fee)
    mocker.patch(f"{EXMS}.get_min_pair_stake_amount", return_value=0.00001)
    mocker.patch(f"{EXMS}.get_max_pair_stake_amount", return_value=float("inf"))
    patch_exchange(mocker)
    default_conf.update(
        {"stake_amount": 100.0, "dry_run_wallet": 1000.0, "strategy": "StrategyTestV3"}
    )
    backtesting = Backtesting(default_conf)
    backtesting._set_strategy(backtesting.strategylist[0])
    backtesting.strategy.stoploss = stoploss
    backtesting.strategy.minimal_roi = {0: 10}  # no ROI exits: trades run to the stop or the end
    backtesting.strategy.position_adjustment_enable = True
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


def test_backtest_without_stoploss(default_conf, fee, mocker, testdatadir):
    # A tight stop stops trades out ...
    with_stop = _backtest(deepcopy(default_conf), fee, mocker, testdatadir, -0.001)
    assert (with_stop["exit_reason"] == ExitType.STOP_LOSS.value).any()

    # ... none without a stop, adds (position adjustment) included
    results = _backtest(default_conf, fee, mocker, testdatadir, None)
    assert not results.empty
    assert not (results["exit_reason"] == ExitType.STOP_LOSS.value).any()
    assert results["stop_loss_abs"].isna().all()
    assert results["stop_loss_ratio"].isna().all()


def test_rpc_status_without_stop(default_conf, ticker, fee, mocker):
    from freqtrade.enums import State
    from freqtrade.rpc import RPC
    from tests.conftest import create_mock_trades, get_patched_freqtradebot

    mocker.patch.multiple(EXMS, fetch_ticker=ticker, get_fee=fee)
    freqtradebot = get_patched_freqtradebot(mocker, default_conf)
    freqtradebot.state = State.RUNNING
    create_mock_trades(fee)
    Trade.commit()
    trade = Trade.get_open_trades()[0]
    trade.stop_loss = 0.0
    trade.stop_loss_pct = None
    trade.initial_stop_loss_pct = None
    Trade.commit()

    status = next(r for r in RPC(freqtradebot)._rpc_trade_status() if r["trade_id"] == trade.id)
    assert status["stop_loss_abs"] is None
    assert status["stop_loss_ratio"] is None
    assert status["stoploss_current_dist"] is None
    assert status["stoploss_current_dist_ratio"] is None
    assert status["stoploss_current_dist_pct"] is None
    assert status["stoploss_entry_dist"] is None
    assert status["stoploss_entry_dist_ratio"] is None
