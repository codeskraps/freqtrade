"""exchange.ohlcv_partial_refresh: a cached pair is updated with the missing candles only."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from pandas.testing import assert_frame_equal

from freqtrade.enums import CandleType
from freqtrade.util import dt_ts
from tests.conftest import EXMS, generate_test_data_raw, get_patched_exchange


START = datetime(2021, 8, 1, tzinfo=UTC)
LIMIT = 100


def _exchange(mocker, conf, partial: bool, data: list, calls: list):
    conf["exchange"]["ohlcv_partial_refresh"] = partial
    exchange = get_patched_exchange(mocker, conf)
    exchange._set_startup_candle_count(conf)
    mocker.patch(f"{EXMS}.ohlcv_candle_limit", return_value=LIMIT)

    async def fetch_ohlcv(pair, timeframe, since=None, limit=None, params=None):
        # The newest `limit` candles opened by now, as Hyperliquid serves a request without since
        calls.append((since, limit))
        opened = [c for c in data if c[0] <= dt_ts()]
        return opened[-limit:]

    exchange._api_async.fetch_ohlcv = fetch_ohlcv
    return exchange


@pytest.mark.parametrize("timeframe", ["5m", "1h"])
def test_partial_refresh_gives_the_full_refresh_dataframe(
    mocker, default_conf, time_machine, timeframe
) -> None:
    step = timedelta(minutes=5) if timeframe == "5m" else timedelta(hours=1)
    data = generate_test_data_raw(timeframe, 400, START.strftime("%Y-%m-%d"))
    pair = ("ETH/BTC", timeframe, CandleType.SPOT)
    full_calls: list = []
    part_calls: list = []
    full = _exchange(mocker, deepcopy(default_conf), False, data, full_calls)
    part = _exchange(mocker, deepcopy(default_conf), True, data, part_calls)

    time_machine.move_to(START + step * 150 + timedelta(seconds=5))
    for ex in (full, part):
        ex.refresh_latest_ohlcv([pair])
    # The first download is the full one in both
    assert full_calls == part_calls == [(None, LIMIT)]

    # One candle later, then two (a missed loop), then one: always the same dataframe
    for candles in (1, 2, 1, 1):
        time_machine.shift(step * candles)
        res_full = full.refresh_latest_ohlcv([pair])[pair]
        res_part = part.refresh_latest_ohlcv([pair])[pair]
        assert_frame_equal(res_full, res_part)
        assert res_part["date"].iloc[-1] == datetime.fromtimestamp(
            full._pairs_last_refresh_time[pair] / 1000, tz=UTC
        )
        assert full_calls[-1] == (None, LIMIT)
        # The last cached candle, the new ones, the forming one and one more
        assert part_calls[-1] == (None, candles + 3)
    assert len(full_calls) == len(part_calls) == 5


def test_partial_refresh_long_wait(mocker, default_conf, time_machine) -> None:
    data = generate_test_data_raw("1h", 400, START.strftime("%Y-%m-%d"))
    pair = ("ETH/BTC", "1h", CandleType.SPOT)
    calls: list = []
    exchange = _exchange(mocker, default_conf, True, data, calls)
    time_machine.move_to(START + timedelta(hours=150, seconds=5))
    exchange.refresh_latest_ohlcv([pair])

    # The longest wait that keeps the cache: all candles since the last one, below the limit
    time_machine.shift(timedelta(hours=LIMIT - 7))
    res = exchange.refresh_latest_ohlcv([pair])[pair]
    assert calls[-1] == (None, LIMIT - 4)
    assert res["date"].diff().dropna().eq(timedelta(hours=1)).all()
    assert res["volume"].gt(0).all()  # no candle filled in for a hole
    # The count never exceeds the candle limit
    time_machine.shift(timedelta(hours=LIMIT))
    assert exchange._partial_refresh_limit(*pair) == LIMIT


def test_partial_refresh_downloads_all_after_a_gap(mocker, default_conf, time_machine) -> None:
    # A gap longer than the candle limit evicts the cache: a full download, as without the setting
    data = generate_test_data_raw("1h", 400, START.strftime("%Y-%m-%d"))
    pair = ("ETH/BTC", "1h", CandleType.SPOT)
    calls: list = []
    exchange = _exchange(mocker, default_conf, True, data, calls)
    time_machine.move_to(START + timedelta(hours=150, seconds=5))
    exchange.refresh_latest_ohlcv([pair])

    time_machine.shift(timedelta(hours=LIMIT + 10))
    res = exchange.refresh_latest_ohlcv([pair])[pair]
    assert calls[-1] == (None, LIMIT)
    assert len(res) == LIMIT - 1


def test_partial_refresh_not_for_uncached_requests(mocker, default_conf, time_machine) -> None:
    # Pairlist downloads (cache=False) keep the full limit
    data = generate_test_data_raw("1h", 400, START.strftime("%Y-%m-%d"))
    pair = ("ETH/BTC", "1h", CandleType.SPOT)
    calls: list = []
    exchange = _exchange(mocker, default_conf, True, data, calls)
    time_machine.move_to(START + timedelta(hours=150, seconds=5))
    exchange.refresh_latest_ohlcv([pair])
    time_machine.shift(timedelta(hours=1))
    exchange.refresh_latest_ohlcv([pair], cache=False)
    assert calls == [(None, LIMIT), (None, LIMIT)]
