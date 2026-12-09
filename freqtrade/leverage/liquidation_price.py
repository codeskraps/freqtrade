import logging

from freqtrade.enums import MarginMode
from freqtrade.exceptions import DependencyException
from freqtrade.exchange import Exchange
from freqtrade.persistence import LocalTrade, Trade
from freqtrade.wallets import Wallets


logger = logging.getLogger(__name__)


def update_liquidation_prices(
    trade: LocalTrade | None = None,
    *,
    exchange: Exchange,
    wallets: Wallets,
    stake_currency: str,
    dry_run: bool = False,
):
    """
    Update trade liquidation price in isolated margin mode.
    Updates liquidation price for all trades in cross margin mode.
    """
    try:
        if exchange.margin_mode == MarginMode.CROSS:
            total_wallet_stake = 0.0
            if dry_run:
                # Parameters only needed for cross margin
                total_wallet_stake = wallets.get_collateral()
                logger.info(
                    "Updating liquidation price for all open trades. "
                    f"Collateral {total_wallet_stake} {stake_currency}."
                )

            open_trades: list[Trade] = Trade.get_open_trades()
            for t in open_trades:
                if t.has_open_position:
                    # TODO: This should be done in a batch update
                    t.set_liquidation_price(
                        exchange.get_liquidation_price(
                            pair=t.pair,
                            open_rate=t.open_rate,
                            is_short=t.is_short,
                            amount=t.amount,
                            stake_amount=t.stake_amount,
                            leverage=t.leverage,
                            wallet_balance=total_wallet_stake,
                            open_trades=open_trades,
                        )
                    )
        elif trade:
            trade.set_liquidation_price(
                exchange.get_liquidation_price(
                    pair=trade.pair,
                    open_rate=trade.open_rate,
                    is_short=trade.is_short,
                    amount=trade.amount,
                    stake_amount=trade.stake_amount,
                    leverage=trade.leverage,
                    # The position's isolated margin: its stake plus the strategy's adjustments
                    wallet_balance=trade.stake_amount + (trade.margin_adjustment or 0.0),
                )
            )
        else:
            raise DependencyException(
                "Trade object is required for updating liquidation price in isolated margin mode."
            )
    except DependencyException:
        logger.warning("Unable to calculate liquidation price")


def removable_isolated_margin(trade: LocalTrade, exchange: Exchange, current_rate: float) -> float:
    """
    Margin that can be removed from an isolated position: what it holds (stake plus the
    strategy's adjustments, less an unrealized loss) above the margin of the position at the
    pair's maximum leverage. The exchange checks its own limits when the margin is removed.
    """
    max_leverage = exchange.get_max_leverage(trade.pair, trade.stake_amount)
    if not max_leverage or max_leverage <= 0 or not current_rate:
        return 0.0
    required = trade.amount * current_rate / max_leverage
    unrealized_loss = min(trade.calc_profit(current_rate), 0.0)
    margin = trade.stake_amount + (trade.margin_adjustment or 0.0) + unrealized_loss
    return max(margin - required, 0.0)
