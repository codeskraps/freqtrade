"""stop_after_loop (fork): a SIGTERM during a bot iteration is held until the iteration ends."""

import os
import signal
from unittest.mock import MagicMock

import pytest

from freqtrade.commands import start_trading
from freqtrade.worker import Worker
from tests.conftest import get_args, get_patched_worker, log_has


@pytest.fixture
def restore_sigterm():
    original = signal.getsignal(signal.SIGTERM)
    yield
    signal.signal(signal.SIGTERM, original)


def test_request_stop_off_by_default(mocker, default_conf) -> None:
    worker = get_patched_worker(mocker, default_conf)
    assert worker.request_stop() is False
    assert worker._stop_requested is False


def test_request_stop_held_while_busy(mocker, default_conf, caplog) -> None:
    default_conf["stop_after_loop"] = True
    worker = get_patched_worker(mocker, default_conf)
    assert worker.request_stop() is True
    assert worker._stop_requested is True
    assert log_has("SIGTERM received: stopping once the current iteration has finished.", caplog)
    # A second SIGTERM stops at once
    assert worker.request_stop() is False


def test_request_stop_while_idle_stops_at_once(mocker, default_conf) -> None:
    default_conf["stop_after_loop"] = True
    worker = get_patched_worker(mocker, default_conf)
    worker._idle = True
    assert worker.request_stop() is False
    assert worker._stop_requested is False


def test_iteration_finishes_before_the_stop(mocker, default_conf) -> None:
    """A stop mid-iteration: the iteration runs to its end, then no sleep, and the bot exits."""
    default_conf["stop_after_loop"] = True
    worker = get_patched_worker(mocker, default_conf)
    sleep_mock = mocker.patch("freqtrade.worker.Worker._sleep")
    steps = []

    def iteration():
        steps.append("order sent")
        assert worker.request_stop() is True  # SIGTERM between the exchange call and the commit
        steps.append("order stored")

    with pytest.raises(KeyboardInterrupt):
        worker._throttle(iteration, throttle_secs=5)
    assert steps == ["order sent", "order stored"]
    assert sleep_mock.call_count == 0
    assert worker._idle is False


def test_run_exits_after_the_iteration(mocker, default_conf) -> None:
    default_conf["stop_after_loop"] = True
    worker = get_patched_worker(mocker, default_conf)
    calls = MagicMock()

    def one_iteration(old_state):
        calls()
        worker._stop_requested = True
        return worker.freqtrade.state

    mocker.patch.object(worker, "_worker", side_effect=one_iteration)
    with pytest.raises(KeyboardInterrupt):
        worker.run()
    assert calls.call_count == 1


@pytest.mark.parametrize("setting,finished", [(True, True), (False, False)])
def test_sigterm_through_start_trading(mocker, restore_sigterm, setting, finished) -> None:
    """A real SIGTERM to the process during Worker.run, through start_trading's handler."""
    steps = []

    def fake_init(self, args, config=None):
        self._config = {"stop_after_loop": setting}
        self._stop_requested = False
        self._idle = False
        self.freqtrade = None

    def fake_run(self):
        steps.append("order sent")
        os.kill(os.getpid(), signal.SIGTERM)
        steps.append("order stored")
        if self._stop_requested:
            raise KeyboardInterrupt()

    mocker.patch.object(Worker, "__init__", fake_init)
    mocker.patch.object(Worker, "run", fake_run)
    exit_mock = mocker.patch.object(Worker, "exit")
    args = ["trade", "-c", "tests/testdata/testconfigs/main_test_config.json"]
    with pytest.raises(KeyboardInterrupt):
        start_trading(get_args(args))
    assert ("order stored" in steps) is finished
    assert exit_mock.call_count == 1
