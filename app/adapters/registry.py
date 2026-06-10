from __future__ import annotations

import httpx

from app.adapters.csmoney import CSMoneyAdapter
from app.adapters.market_csgo import MarketCsgoAdapter
from app.adapters.steam import SteamAdapter
from app.adapters.waxpeer import WaxpeerAdapter
from app.config import Settings
from app.schemas import MarketInfo


class AdapterRegistry:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.adapters = {
            "steam": SteamAdapter(settings, client),
            "waxpeer": WaxpeerAdapter(settings, client),
            "market_csgo": MarketCsgoAdapter(settings, client),
            "csmoney": CSMoneyAdapter(settings, client),
        }

    def get(self, market_id: str):
        return self.adapters[market_id]

    def list_market_info(self) -> list[MarketInfo]:
        return [MarketInfo(**adapter.info()) for adapter in self.adapters.values()]

    def ids(self) -> list[str]:
        return list(self.adapters.keys())
