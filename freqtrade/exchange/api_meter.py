"""
API meter (exchange.api_meter): counts the exchange's rate-limit use per minute and logs it.

Real requests are counted where ccxt signs them (sync and async, retries included); in dry-run,
the order calls that stay local are counted as the exchange would have seen them live.
"""

import logging
import time
from collections import Counter
from collections.abc import Callable
from threading import Lock
from typing import Any, NamedTuple


logger = logging.getLogger(__name__)


class ApiCost(NamedTuple):
    """The rate-limit cost of one request."""

    kind: str  # the request's name, e.g. "orderStatus" or "order"
    weight: int  # weight against the IP limit
    requests: int = 0  # requests against the address limit (not cancels)
    cancels: int = 0  # cancels against the address's cancel allowance


class ApiMeter:
    """Sums ApiCosts per minute and logs each minute once the next one starts."""

    def __init__(self, exchange_name: str, ip_limit: int | None = None) -> None:
        self._name = exchange_name
        self._ip_limit = ip_limit
        self._lock = Lock()
        self._minute: int | None = None
        self._weight: Counter[str] = Counter()
        self._requests = 0
        self._cancels = 0
        self._total_requests = 0
        self._total_cancels = 0

    def add(self, cost: ApiCost | None, now: float | None = None) -> None:
        if cost is None:
            return
        minute = int((time.time() if now is None else now) // 60)
        with self._lock:
            if self._minute is not None and minute != self._minute:
                self._log_minute(self._minute)
                self._weight.clear()
                self._requests = self._cancels = 0
            self._minute = minute
            self._weight[cost.kind] += cost.weight
            self._requests += cost.requests
            self._cancels += cost.cancels
            self._total_requests += cost.requests
            self._total_cancels += cost.cancels

    def _log_minute(self, minute: int) -> None:
        start = time.strftime("%H:%M", time.gmtime(minute * 60))
        weight = sum(self._weight.values())
        limit = f" of {self._ip_limit}" if self._ip_limit else ""
        by_kind = ", ".join(f"{kind} {w}" for kind, w in self._weight.most_common())
        logger.info(
            f"API meter {self._name} {start} UTC: IP weight {weight}{limit}, "
            f"address requests {self._requests}, cancels {self._cancels} "
            f"(since start: {self._total_requests} requests, {self._total_cancels} cancels). "
            f"Weight by request: {by_kind}."
        )

    def wrap_sign(self, api: Any, cost_of: Callable[[str, dict], ApiCost | None]) -> None:
        """Count every request of a ccxt instance: ccxt calls sign() once per request sent."""
        sign = api.sign

        def metered_sign(path, api_type="public", method="GET", params=None, *args, **kwargs):
            try:
                self.add(cost_of(path, params or {}))
            except Exception:
                logger.exception("API meter: could not count a request.")
            return sign(path, api_type, method, {} if params is None else params, *args, **kwargs)

        api.sign = metered_sign
