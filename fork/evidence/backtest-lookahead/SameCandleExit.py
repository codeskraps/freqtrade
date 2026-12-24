from freqtrade.strategy import IStrategy


class SameCandleExit(IStrategy):
    timeframe = "1h"
    minimal_roi = {}
    stoploss = -0.99

    def populate_indicators(self, dataframe, metadata):
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        dataframe["enter_long"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe, metadata):
        return dataframe

    def custom_entry_price(self, pair, trade, current_time, proposed_rate, entry_tag, side, **kwargs):
        return proposed_rate * 0.995

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if current_rate > trade.open_rate * 1.004:
            return "profit"
