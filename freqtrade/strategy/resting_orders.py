"""
Resting order sets: a strategy declares the limit orders that should rest for a trade
(IStrategy.resting_entry_orders), and the bot or the backtester makes the open orders match.
"""

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from freqtrade.exchange import amount_to_contract_precision, price_to_precision
from freqtrade.persistence import LocalTrade, Order


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LimitOrder:
    """
    A limit order that should rest for a trade.
    Entry orders are sized by `stake` (in the stake currency, before leverage).
    """

    price: float
    stake: float | None = None
    amount: float | None = None
    tag: str | None = None


OrderKey = tuple[float, float]


def valid_entry_orders(orders: object, pair: str) -> list[LimitOrder]:
    """
    The usable entries of a resting_entry_orders() result: LimitOrders with a positive
    price and stake. Anything else is left out with a warning.
    """
    if not isinstance(orders, list | tuple):
        logger.warning(f"resting_entry_orders for {pair} did not return a list: {orders!r}.")
        return []
    valid = []
    for order in orders:
        if (
            isinstance(order, LimitOrder)
            and isinstance(order.price, int | float)
            and isinstance(order.stake, int | float)
            and isfinite(order.price)
            and isfinite(order.stake)
            and order.price > 0
            and order.stake > 0
        ):
            valid.append(order)
        else:
            logger.warning(f"Ignoring invalid resting entry order for {pair}: {order!r}.")
    return valid


def resting_entry_set(
    orders: object, pair: str, position_adjustment_enable: bool
) -> list[LimitOrder]:
    """
    The orders to rest from a resting_entry_orders() result. More than one entry order
    needs position_adjustment_enable: without it only the first is used.
    """
    valid = valid_entry_orders(orders, pair)
    if len(valid) > 1 and not position_adjustment_enable:
        logger.warning(
            f"More than one resting entry order for {pair} needs position_adjustment_enable, "
            "using only the first one."
        )
        valid = valid[:1]
    return valid


def order_key(trade: LocalTrade, price: float, amount: float) -> OrderKey:
    """Price and amount after the pair's precision, to compare orders."""
    return (
        price_to_precision(price, trade.price_precision, trade.precision_mode_price),
        amount_to_contract_precision(
            amount, trade.amount_precision, trade.precision_mode, trade.contract_size
        ),
    )


def entry_key(trade: LocalTrade, order: LimitOrder) -> OrderKey:
    """The key of a desired entry order: its amount follows from stake, price and leverage."""
    price = price_to_precision(order.price, trade.price_precision, trade.precision_mode_price)
    return order_key(trade, price, (order.stake or 0.0) / price * trade.leverage)


class RestingOrderTracker:
    """
    Remembers, per trade, when its resting orders were last reconciled, what each order
    was requested as (the exchange or the stake checks may change the amount), and which
    requested orders could not be placed (so they do not trigger a replacement each time).
    Kept in memory: after a restart the first reconcile compares the orders as placed.
    """

    def __init__(self) -> None:
        self._requested: dict[int, dict[str, OrderKey]] = {}
        self._rejected: dict[int, list[OrderKey]] = {}
        self._seen: dict[int, tuple[datetime, float]] = {}

    @staticmethod
    def _filled(trade: LocalTrade) -> float:
        return sum(o.safe_filled for o in trade.orders)

    def due(self, trade: LocalTrade, candle: datetime) -> bool:
        """A new candle or a fill since the last reconcile of this trade."""
        return self._seen.get(trade.id) != (candle, self._filled(trade))

    def mark_seen(self, trade: LocalTrade, candle: datetime) -> None:
        self._seen[trade.id] = (candle, self._filled(trade))

    def placed(self, trade: LocalTrade, order: Order, requested: OrderKey) -> None:
        self._requested.setdefault(trade.id, {})[order.order_id] = requested

    def set_rejected(self, trade: LocalTrade, rejected: list[OrderKey]) -> None:
        self._rejected[trade.id] = rejected

    def same(self, trade: LocalTrade, desired: list[LimitOrder], open_orders: list[Order]) -> bool:
        """
        True if the open orders are the desired ones: the same prices and amounts, ignoring
        desired orders that could not be placed the last time this set was placed.
        """
        want = Counter(entry_key(trade, o) for o in desired)
        want.subtract(self._rejected.get(trade.id, []))
        requested = self._requested.get(trade.id, {})
        have = Counter(
            requested.get(o.order_id) or order_key(trade, o.ft_price, o.ft_amount)
            for o in open_orders
        )
        return +want == have

    def forget(self, open_trade_ids: set[int]) -> None:
        """Drop the state of trades that are no longer open."""
        for state in (self._seen, self._rejected, self._requested):
            for trade_id in [t for t in state if t not in open_trade_ids]:
                state.pop(trade_id)
