from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.adapters.base import MarketAdapter
from app.models import MarketCapabilities, MarketQuote, PriceLevel, PricePoint
from app.services.normalize import normalize_item_name, normalized_key, parse_int_like, scale_milli_price


class MarketCsgoAdapter(MarketAdapter):
    market_id = "market_csgo"
    label = "market.csgo.com"
    capabilities = MarketCapabilities(
        supports_discovery=False,
        supports_exact_lookup=True,
        supports_history=True,
        supports_sales_14d=True,
        supports_batch_lookup=True,
        supports_orderbook=True,
    )
    note = "Для точных lookup-запросов нужен API key market.csgo.com."

    @property
    def enabled(self) -> bool:
        return bool(self.settings.market_csgo_api_key)

    @property
    def fee_pct(self) -> float:
        return self.settings.market_csgo_sell_fee_pct

    @property
    def requests_per_second(self) -> float:
        return self.settings.market_csgo_rps

    @property
    def quote_batch_size(self) -> int:
        return max(1, min(self.settings.quote_batch_size, 50))

    async def get_quote(self, item_name: str) -> MarketQuote:
        item_name = normalize_item_name(item_name)
        return (await self.get_quotes([item_name])).get(
            item_name,
            self.unavailable_quote(item_name, "market.csgo.com lookup returned no result."),
        )

    async def get_quotes(self, item_names: list[str]) -> dict[str, MarketQuote]:
        normalized_names = list(dict.fromkeys(normalize_item_name(name) for name in item_names if normalize_item_name(name)))
        if not self.settings.market_csgo_api_key:
            return {
                name: self.unavailable_quote(name, "Set ARB_MARKET_CSGO_API_KEY to enable market.csgo.com lookups.")
                for name in normalized_names
            }

        quotes: dict[str, MarketQuote] = {}
        missing: list[str] = []
        for name in normalized_names:
            cached = self.cache.get(f"marketcsgo:quote:{name}")
            if cached is None:
                missing.append(name)
            else:
                quotes[name] = cached

        if not missing:
            return quotes

        try:
            history_data = await self._get_json(
                f"{self.settings.market_csgo_api_url}/api/v2/get-list-items-info",
                params=[
                    ("key", self.settings.market_csgo_api_key),
                    *[("list_hash_name[]", name) for name in missing],
                ],
                cache_key=f"marketcsgo:history:{'|'.join(missing)}",
                ttl=300,
            )
        except Exception as exc:  # pragma: no cover - network path
            history_data = {"_history_error": str(exc)}

        for name in missing:
            if name in quotes:
                continue
            try:
                price_data = await self._get_json(
                    f"{self.settings.market_csgo_api_url}/api/v2/search-item-by-hash-name",
                    params={
                        "key": self.settings.market_csgo_api_key,
                        "hash_name": name,
                    },
                    cache_key=f"marketcsgo:search:{name}",
                    ttl=90,
                )
                info_blob = self._extract_history_blob(history_data, name)
                if history_data.get("_history_error"):
                    price_data["_history_error"] = history_data["_history_error"]
                quote = self._quote_from_payload(name, price_data, info_blob)
            except Exception as exc:  # pragma: no cover - network path
                quote = self.unavailable_quote(name, f"market.csgo.com lookup failed: {exc}")
            self.cache.set(f"marketcsgo:quote:{name}", quote, ttl_seconds=90)
            quotes[name] = quote

        return quotes

    def _quote_from_payload(
        self,
        item_name: str,
        price_data: dict[str, Any],
        info_blob: dict[str, Any] | None,
    ) -> MarketQuote:
        entries = price_data.get("data") or []
        first = entries[0] if entries else None
        currency = str(price_data.get("currency") or (info_blob or {}).get("currency") or self.settings.base_currency or "RUB").upper()
        fallback_price = scale_milli_price((info_blob or {}).get("min"), currency=currency)
        if not first and fallback_price is None:
            return self.unavailable_quote(item_name, "No market.csgo.com offer found for this item.")

        price = scale_milli_price(first.get("price"), currency=currency) if first else fallback_price
        if price is None:
            return self.unavailable_quote(item_name, "market.csgo.com returned an unusable price.")
        sell_orders = parse_int_like(first.get("count") if first else None)

        history = self._parse_history_points(info_blob)
        sales_14d = self._count_recent_sales(history, 14)
        asks = self._parse_entries_as_asks(entries, currency)
        if not asks:
            asks = [PriceLevel(price=price, quantity=float(sell_orders or 1))]
        bids = self._parse_bid_levels(info_blob, currency)

        return MarketQuote(
            market=self.market_id,
            label=self.label,
            name=item_name,
            normalized_name=normalized_key(item_name),
            price=price,
            currency=currency,
            sell_orders=sell_orders,
            sales_14d=sales_14d,
            history=history,
            asks=asks,
            bids=bids,
            hold_days=self.settings.default_hold_days,
            fee_pct=self.fee_pct,
            extra={
                "currency": currency,
                "min": info_blob.get("min") if info_blob else None,
                "max": info_blob.get("max") if info_blob else None,
                "average": info_blob.get("average") if info_blob else None,
                "history_warning": price_data.get("_history_error"),
            },
        )

    def _parse_entries_as_asks(self, entries: list[dict[str, Any]], currency: str) -> list[PriceLevel]:
        asks: list[PriceLevel] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            price = scale_milli_price(entry.get("price"), currency=currency)
            if price is None or price <= 0:
                continue
            quantity = parse_int_like(entry.get("count")) or 1
            asks.append(PriceLevel(price=price, quantity=float(quantity)))
        return sorted(asks, key=lambda level: level.price)

    def _parse_bid_levels(self, payload: dict[str, Any] | None, currency: str) -> list[PriceLevel]:
        if not payload:
            return []
        rows = payload.get("bids") or payload.get("buy_offers") or payload.get("orders") or []
        if not isinstance(rows, list):
            return []
        bids: list[PriceLevel] = []
        for row in rows:
            if isinstance(row, dict):
                raw_price = row.get("price") or row.get("p")
                raw_qty = row.get("count") or row.get("quantity") or row.get("q")
            elif isinstance(row, list) and row:
                raw_price = row[0]
                raw_qty = row[1] if len(row) > 1 else 1
            else:
                continue
            price = scale_milli_price(raw_price, currency=currency)
            if price is None or price <= 0:
                continue
            bids.append(PriceLevel(price=price, quantity=float(parse_int_like(raw_qty) or 1)))
        return sorted(bids, key=lambda level: level.price, reverse=True)

    def _extract_history_blob(self, payload: dict[str, Any], item_name: str) -> dict[str, Any] | None:
        data = payload.get("data") or {}
        if item_name in data and isinstance(data[item_name], dict):
            return data[item_name]
        normalized = normalized_key(item_name)
        for key, value in data.items():
            if normalized_key(key) == normalized and isinstance(value, dict):
                return value
        return None

    def _parse_history_points(self, payload: dict[str, Any] | None) -> list[PricePoint]:
        if not payload:
            return []
        history_rows = payload.get("history") or []
        points: list[PricePoint] = []
        for row in history_rows:
            if not isinstance(row, list) or len(row) < 2:
                continue
            try:
                ts = datetime.fromtimestamp(int(row[0]), tz=timezone.utc)
                price_float = float(row[1])
            except (TypeError, ValueError, OSError):
                continue
            points.append(PricePoint(timestamp=ts, price=price_float, volume=1))
        return points

    def _count_recent_sales(self, history: list[PricePoint], days: int) -> int | None:
        if not history:
            return None
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        return sum(1 for point in history if point.timestamp >= cutoff)
