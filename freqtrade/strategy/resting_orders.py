"""
Resting order sets: a strategy declares the limit orders that should rest for a trade
(IStrategy.resting_entry_orders / resting_exit_orders), and the bot or the backtester makes
the open orders match.
"""

import logging
from collections import Counter
from collections.abc import Callable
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
    Entry orders are sized by `stake` (in the stake currency, before leverage),
    exit orders by `amount` (in the base currency, as trade.amount).
    """

    price: float
    stake: float | None = None
    amount: float | None = None
    tag: str | None = None


OrderKey = tuple[float, float]


def _positive(value: object) -> bool:
    return isinstance(value, int | float) and isfinite(value) and value > 0


def _valid_orders(orders: object, pair: str, size: str, callback: str) -> list[LimitOrder]:
    """LimitOrders with a positive price and size; anything else is left out with a warning."""
    if not isinstance(orders, list | tuple):
        logger.warning(f"{callback} for {pair} did not return a list: {orders!r}.")
        return []
    valid = []
    for order in orders:
        if (
            isinstance(order, LimitOrder)
            and _positive(order.price)
            and _positive(getattr(order, size))
        ):
            valid.append(order)
        else:
            logger.warning(f"Ignoring invalid order of {callback} for {pair}: {order!r}.")
    return valid


def valid_entry_orders(orders: object, pair: str) -> list[LimitOrder]:
    """The usable entries of a resting_entry_orders() result: a positive price and stake."""
    return _valid_orders(orders, pair, "stake", "resting_entry_orders")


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


def resting_exit_set(orders: object, trade: LocalTrade) -> list[LimitOrder]:
    """
    The orders to rest from a resting_exit_orders() result: a positive price and amount,
    together at most the trade's amount (the order that goes past it is reduced to what is
    left, later ones are left out).
    """
    valid = _valid_orders(orders, trade.pair, "amount", "resting_exit_orders")
    capped = []
    left = trade.amount
    for order in valid:
        amount = min(order.amount or 0.0, left)
        if amount <= 0:
            logger.warning(
                f"Resting exit orders for {trade.pair} exceed the trade's amount "
                f"{trade.amount}, leaving out {order!r}."
            )
            continue
        if amount != order.amount:
            order = LimitOrder(order.price, amount=amount, tag=order.tag)
        capped.append(order)
        left -= amount
    return capped


def split_refused_exits(
    trade: LocalTrade, orders: list[LimitOrder], min_stake: Callable[[float], float | None]
) -> tuple[list[LimitOrder], list[LimitOrder]]:
    """
    Split resting exit orders into the ones to place and the ones the exchange would refuse
    or that would leave a position too small to exit, checked the same way live and in
    backtesting. An order is refused when its amount is 0 after the exchange's precision,
    when its stake is below the pair's minimum, or when the position left after it and the
    orders closer to the price fill would be below the minimum (and not 0).
    :param min_stake: the pair's minimum stake at a price, for the trade's leverage
    :return: (orders to place, refused orders), each in the given order
    """

    def precise(amount: float) -> float:
        return amount_to_contract_precision(
            amount, trade.amount_precision, trade.precision_mode, trade.contract_size
        )

    refused: list[LimitOrder] = []
    left = trade.amount
    for order in sorted(orders, key=lambda o: o.price, reverse=trade.is_short):
        amount = precise(order.amount or 0.0)
        minimum = min_stake(order.price) or 0.0
        stake = amount * order.price / trade.leverage
        rest = max(precise(left - amount), 0.0) * order.price / trade.leverage
        if amount <= 0:
            reason = "its amount is 0 after the exchange's precision"
        elif stake < minimum:
            reason = f"its stake {stake:.8g} is below the minimum of {minimum:.8g}"
        elif 0 < rest < minimum:
            reason = (
                f"the position left after it, {rest:.8g}, would be below the minimum of "
                f"{minimum:.8g}"
            )
        else:
            left -= amount
            continue
        logger.warning(f"Leaving out {order} for {trade.pair}: {reason}.")
        refused.append(order)
    place = [o for o in orders if not any(o is r for r in refused)]
    return place, refused


def filled_amount(trade: LocalTrade) -> float:
    """What the trade's orders have filled, entries and exits: it changes with any fill."""
    return sum(o.safe_filled for o in trade.orders)


def nearest_entries_first(orders: list[LimitOrder], is_short: bool) -> list[LimitOrder]:
    """
    Entry orders closest to the price first (the highest for a long, the lowest for a
    short): when the balance runs out, the ones left out are the far ones.
    """
    return sorted(orders, key=lambda o: o.price, reverse=not is_short)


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


def exit_key(trade: LocalTrade, order: LimitOrder) -> OrderKey:
    """The key of a desired exit order."""
    return order_key(trade, order.price, order.amount or 0.0)


class RestingOrderTracker:
    """
    Remembers, per trade, when its resting orders were last reconciled, what each order
    was requested as (the exchange or the stake checks may change the amount), and which
    requested orders could not be placed (so they do not trigger a replacement each time).
    Kept in memory: after a restart the first reconcile compares the orders as placed.
    """

    def __init__(self) -> None:
        self._requested: dict[int, dict[str, OrderKey]] = {}
        self._rejected: dict[tuple[int, str], list[OrderKey]] = {}
        self._seen: dict[int, tuple[datetime, float]] = {}

    def due(self, trade: LocalTrade, candle: datetime) -> bool:
        """A new candle or a fill since the last reconcile of this trade."""
        return self._seen.get(trade.id) != (candle, filled_amount(trade))

    def mark_seen(self, trade: LocalTrade, candle: datetime) -> None:
        self._seen[trade.id] = (candle, filled_amount(trade))

    def placed(self, trade: LocalTrade, order: Order, requested: OrderKey) -> None:
        self._requested.setdefault(trade.id, {})[order.order_id] = requested

    def set_rejected(self, trade: LocalTrade, side: str, rejected: list[OrderKey]) -> None:
        self._rejected[(trade.id, side)] = rejected

    def diff(
        self, trade: LocalTrade, side: str, desired: list[OrderKey], open_orders: list[Order]
    ) -> tuple[list[Order], list[int]] | None:
        """
        Match the open orders to the desired ones by price and amount (an order by what it
        was requested as), so only the difference is cancelled and placed.
        :return: None when nothing is to be done: every open order is desired, and the desired
            orders without an open order are the ones that could not be placed the last time.
            Otherwise (the open orders to cancel, the indexes of the desired orders to place).
        """
        requested = self._requested.get(trade.id, {})
        unmatched = list(range(len(desired)))
        cancel = []
        for order in open_orders:
            key = requested.get(order.order_id) or order_key(trade, order.ft_price, order.ft_amount)
            index = next((i for i in unmatched if desired[i] == key), None)
            if index is None:
                cancel.append(order)
            else:
                unmatched.remove(index)
        missing = Counter(desired[i] for i in unmatched)
        missing.subtract(self._rejected.get((trade.id, side), []))
        if not cancel and not +missing:
            return None
        return cancel, unmatched

    def forget(self, open_trade_ids: set[int]) -> None:
        """Drop the state of trades that are no longer open."""
        for trade_id in [t for t in self._seen if t not in open_trade_ids]:
            self._seen.pop(trade_id, None)
            self._requested.pop(trade_id, None)
        for key in [k for k in self._rejected if k[0] not in open_trade_ids]:
            self._rejected.pop(key)
