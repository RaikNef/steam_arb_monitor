from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.config import Settings
from app.models import MarketCapabilities, MarketQuote
from app.services.cache import TTLMemoryCache
from app.services.normalize import normalize_item_name, normalized_key
from app.services.rate_limit import AsyncRateLimiter


class MarketAdapter(ABC):
    market_id: str = "base"
    label: str = "Base"
    experimental: bool = False
    note: str | None = None
    capabilities = MarketCapabilities()

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.client = client
        self.cache: TTLMemoryCache[Any] = TTLMemoryCache(settings.cache_ttl_seconds)
        self.rate_limiter = AsyncRateLimiter(self.requests_per_second)

    @property
    def enabled(self) -> bool:
        return True

    @property
    def fee_pct(self) -> float:
        return 0.0

    @property
    def requests_per_second(self) -> float:
        return 1.0

    @property
    def quote_batch_size(self) -> int:
        return 1

    def info(self) -> dict[str, Any]:
        return {
            "id": self.market_id,
            "label": self.label,
            "enabled": self.enabled,
            "experimental": self.experimental,
            "supports_discovery": self.capabilities.supports_discovery,
            "supports_full_discovery": self.capabilities.supports_full_discovery,
            "supports_exact_lookup": self.capabilities.supports_exact_lookup,
            "supports_history": self.capabilities.supports_history,
            "supports_sales_14d": self.capabilities.supports_sales_14d,
            "supports_batch_lookup": self.capabilities.supports_batch_lookup,
            "supports_orderbook": self.capabilities.supports_orderbook,
            "note": self.note,
        }

    def unavailable_quote(self, item_name: str, reason: str) -> MarketQuote:
        return MarketQuote(
            market=self.market_id,
            label=self.label,
            name=normalize_item_name(item_name),
            normalized_name=normalized_key(item_name),
            price=None,
            currency=self.settings.base_currency,
            hold_days=self.settings.default_hold_days,
            fee_pct=self.fee_pct,
            unavailable_reason=reason,
        )

    async def search_items(self, query: str, limit: int) -> list[str]:
        return []

    async def search_all_items(self, limit: int | None = None) -> list[str]:
        effective_limit = max(limit or 1000, 1)
        return await self.search_items("", effective_limit)

    @abstractmethod
    async def get_quote(self, item_name: str) -> MarketQuote:
        raise NotImplementedError

    async def get_quotes(self, item_names: list[str]) -> dict[str, MarketQuote]:
        quotes: dict[str, MarketQuote] = {}
        for item_name in item_names:
            normalized = normalize_item_name(item_name)
            quotes[normalized] = await self.get_quote(normalized)
        return quotes

    async def _get_json(
        self,
        url: str,
        *,
        params: Any | None = None,
        cache_key: str | None = None,
        ttl: int | None = None,
    ) -> Any:
        if cache_key:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        await self.rate_limiter.wait()
        response = await self.client.get(url, params=params)
        response.raise_for_status()
        data = response.json()

        if cache_key:
            self.cache.set(cache_key, data, ttl_seconds=ttl)
        return data

    async def _post_json(
        self,
        url: str,
        *,
        params: Any | None = None,
        json_body: dict[str, Any] | None = None,
        cache_key: str | None = None,
        ttl: int | None = None,
    ) -> Any:
        if cache_key:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        await self.rate_limiter.wait()
        response = await self.client.post(url, params=params, json=json_body)
        response.raise_for_status()
        data = response.json()

        if cache_key:
            self.cache.set(cache_key, data, ttl_seconds=ttl)
        return data
