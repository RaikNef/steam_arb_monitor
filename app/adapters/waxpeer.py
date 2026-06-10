from __future__ import annotations

from typing import Any

from app.adapters.base import MarketAdapter
from app.models import MarketCapabilities, MarketQuote, PriceLevel
from app.services.normalize import normalize_item_name, normalized_key, scale_milli_price


class WaxpeerAdapter(MarketAdapter):
    market_id = "waxpeer"
    label = "WAXPEER"
    capabilities = MarketCapabilities(
        supports_discovery=False,
        supports_exact_lookup=True,
        supports_history=False,
        supports_sales_14d=False,
        supports_batch_lookup=True,
        supports_orderbook=True,
    )
    note = "Для точного поиска нужен WAXPEER API key. История по name-based listings в API сейчас отключена."
    source_currency = "USD"

    @property
    def enabled(self) -> bool:
        return bool(self.settings.waxpeer_api_key)

    @property
    def fee_pct(self) -> float:
        return self.settings.waxpeer_sell_fee_pct

    @property
    def requests_per_second(self) -> float:
        return self.settings.waxpeer_rps

    @property
    def quote_batch_size(self) -> int:
        return max(1, self.settings.quote_batch_size)

    async def get_quote(self, item_name: str) -> MarketQuote:
        item_name = normalize_item_name(item_name)
        return (await self.get_quotes([item_name])).get(
            item_name,
            self.unavailable_quote(item_name, "WAXPEER lookup returned no result."),
        )

    async def get_quotes(self, item_names: list[str]) -> dict[str, MarketQuote]:
        normalized_names = list(dict.fromkeys(normalize_item_name(name) for name in item_names if normalize_item_name(name)))
        if not self.settings.waxpeer_api_key:
            return {
                name: self.unavailable_quote(name, "Set ARB_WAXPEER_API_KEY to enable WAXPEER lookups.")
                for name in normalized_names
            }

        quotes: dict[str, MarketQuote] = {}
        missing: list[str] = []
        for name in normalized_names:
            cached = self.cache.get(f"waxpeer:quote:{name}")
            if cached is None:
                missing.append(name)
            else:
                quotes[name] = cached

        if not missing:
            return quotes

        try:
            data = await self._post_json(
                f"{self.settings.waxpeer_api_url}/v1/mass-info",
                params={
                    "api": self.settings.waxpeer_api_key,
                    "game": "csgo",
                },
                json_body={
                    "name": missing,
                    "sell": 1,
                },
                ttl=90,
            )
        except Exception as exc:  # pragma: no cover - network path
            for name in missing:
                quotes[name] = self.unavailable_quote(name, f"WAXPEER lookup failed: {exc}")
            return quotes

        for name in missing:
            item_blob = self._extract_named_entry(data, name)
            if not item_blob:
                quote = self.unavailable_quote(name, "No WAXPEER listing found for this item.")
            else:
                quote = self._quote_from_item_blob(name, item_blob)
            self.cache.set(f"waxpeer:quote:{name}", quote, ttl_seconds=90)
            quotes[name] = quote

        return quotes

    def _quote_from_item_blob(self, item_name: str, item_blob: dict[str, Any]) -> MarketQuote:
        if not item_blob:
            return self.unavailable_quote(item_name, "No WAXPEER listing found for this item.")

        listings = list(item_blob.get("listings") or [])
        best = listings[0] if listings else {}
        price = scale_milli_price(best.get("price"), currency=self.source_currency)
        steam_price = scale_milli_price(best.get("steam_price"), currency=self.source_currency)
        if price is None:
            return self.unavailable_quote(item_name, "WAXPEER returned a listing without a usable price.")

        asks = self._parse_listings_as_asks(listings)
        return MarketQuote(
            market=self.market_id,
            label=self.label,
            name=item_name,
            normalized_name=normalized_key(item_name),
            price=price,
            currency=self.source_currency,
            sell_orders=len(listings) if listings else None,
            sales_14d=None,
            history=[],
            asks=asks,
            bids=[],
            hold_days=self.settings.default_hold_days,
            fee_pct=self.fee_pct,
            extra={
                "steam_price": steam_price,
                "history_supported": False,
                "top_listing": best,
            },
        )

    def _parse_listings_as_asks(self, listings: list[dict[str, Any]]) -> list[PriceLevel]:
        asks: list[PriceLevel] = []
        for listing in listings:
            if not isinstance(listing, dict):
                continue
            price = scale_milli_price(listing.get("price"), currency=self.source_currency)
            if price is None or price <= 0:
                continue
            asks.append(PriceLevel(price=price, quantity=1.0))
        return sorted(asks, key=lambda level: level.price)

    def _extract_named_entry(self, payload: dict[str, Any], item_name: str) -> dict[str, Any] | None:
        data = payload.get("data") or {}
        if item_name in data:
            entry = data[item_name]
            if isinstance(entry, dict):
                return entry
        normalized = normalized_key(item_name)
        for key, value in data.items():
            if normalized_key(key) == normalized and isinstance(value, dict):
                return value
        return None
