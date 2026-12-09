# Backtests read the closed-trade profit from a running total instead of summing every closed trade.
import random
from datetime import timedelta

import pytest

from freqtrade.persistence import LocalTrade, Trade
from freqtrade.util import dt_now
from tests.conftest import create_mock_trades


def _bt_trade(fee, i: int) -> LocalTrade:
    return LocalTrade(
        id=i,
        pair="ETH/BTC",
        stake_amount=0.001,
        amount=1,
        open_date=dt_now() - timedelta(hours=1),
        fee_open=fee.return_value,
        fee_close=fee.return_value,
        exchange="binance",
        open_rate=1,
        is_open=True,
    )


@pytest.mark.usefixtures("init_persistence")
def test_bt_total_closed_profit_running_total(fee):
    Trade.use_db = False
    try:
        Trade.reset_trades()
        assert Trade.get_total_closed_profit() == 0

        rng = random.Random(42)
        for i in range(1, 501):
            trade = _bt_trade(fee, i)
            LocalTrade.add_bt_trade(trade)
            trade.close_profit_abs = rng.uniform(-3, 3) / 7  # floats that round differently
            trade.is_open = False
            LocalTrade.close_bt_trade(trade)
            # Bit-identical to summing the closed trades in order (no approx)
            expected = sum(t.close_profit_abs for t in Trade.bt_trades)
            assert Trade.get_total_closed_profit() == expected

        # Closed trades added directly (as the mock trades) count too
        create_mock_trades(fee, use_db=False)
        expected = sum(t.close_profit_abs for t in Trade.bt_trades)
        assert Trade.get_total_closed_profit() == expected

        # A new backtest starts from 0
        Trade.reset_trades()
        assert Trade.get_total_closed_profit() == 0
    finally:
        Trade.use_db = True


@pytest.mark.usefixtures("init_persistence")
@pytest.mark.parametrize(
    "profits",
    [
        [1e16, 1.0, -1e16],  # a plain running += gives 0.0, sum() gives 1.0
        [0.1] * 10,
        [-0.3, 0.1, 0.2],
        [1e-17, -1.0, 1.0, 1e-17],
    ],
)
def test_bt_total_closed_profit_matches_sum(fee, profits):
    Trade.use_db = False
    try:
        Trade.reset_trades()
        for i, profit in enumerate(profits, start=1):
            trade = _bt_trade(fee, i)
            LocalTrade.add_bt_trade(trade)
            trade.close_profit_abs = profit
            trade.is_open = False
            LocalTrade.close_bt_trade(trade)
        assert Trade.get_total_closed_profit() == (sum(profits) or 0)
    finally:
        Trade.use_db = True
