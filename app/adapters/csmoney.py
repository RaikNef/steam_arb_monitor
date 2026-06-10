from __future__ import annotations

from app.models import MarketCapabilities
from app.adapters.base import MarketAdapter


class CSMoneyAdapter(MarketAdapter):
    market_id = "csmoney"
    label = "CS.MONEY"
    experimental = True
    capabilities = MarketCapabilities(
        supports_discovery=False,
        supports_exact_lookup=False,
        supports_history=False,
        supports_sales_14d=False,
    )
    note = (
        "После изменений Steam CS.MONEY завязан на browser extension и session cookies. "
        "В scaffold оставлен только experimental placeholder без скрытого обхода защиты."
    )

    @property
    def enabled(self) -> bool:
        return False

    @property
    def requests_per_second(self) -> float:
        return self.settings.csmoney_rps

    async def get_quote(self, item_name: str):
        return self.unavailable_quote(
            item_name,
            "CS.MONEY adapter is a placeholder. Implement your own authorized Playwright/browser-session connector if you want to use it.",
        )
