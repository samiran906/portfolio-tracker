"""Orchestration for latest intraday FX refreshes."""

from market_data.fx_intraday_storage import FxIntradayStorage
from market_data.providers.yahoo_fx_intraday_provider import (
    YahooFinanceFxIntradayProvider,
)


class FxIntradayService:
    """Fetch and persist the latest completed intraday FX candle."""

    def __init__(self, storage: FxIntradayStorage, provider=None):
        self.storage = storage
        self.provider = provider or YahooFinanceFxIntradayProvider()

    def refresh_latest(self):
        bar = self.provider.get_latest()

        if bar is None:
            return {
                "status": "no_data",
                "records_written": 0,
                "quote_time": None,
                "provider": "YAHOO_1M",
            }

        records = self.storage.save_intraday([bar])

        return {
            "status": "success" if records else "unchanged",
            "records_written": records,
            "quote_time": bar.quote_time,
            "provider": "YAHOO_1M",
        }
