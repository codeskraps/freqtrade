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

    def custom_entry_price(self, proposed_rate, **kwargs):
        return proposed_rate * 0.995

    def custom_exit(self, trade, current_rate, **kwargs):
        if current_rate > trade.open_rate * 1.004:
            return "profit"
