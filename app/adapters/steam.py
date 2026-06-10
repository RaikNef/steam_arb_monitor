from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.adapters.base import MarketAdapter
from app.adapters.errors import PartialDiscoveryError
from app.models import MarketCapabilities, MarketQuote, PriceLevel, PricePoint
from app.services.normalize import normalize_item_name, normalized_key, parse_int_like, parse_money_like


STEAM_CURRENCY_CODES: dict[int, str] = {
    1: "USD",
    2: "GBP",
    3: "EUR",
    4: "CHF",
    5: "RUB",
    6: "PLN",
    7: "BRL",
    8: "JPY",
    9: "NOK",
    10: "IDR",
    11: "MYR",
    12: "PHP",
    13: "SGD",
    14: "THB",
    15: "VND",
    16: "KRW",
    17: "TRY",
    18: "UAH",
    19: "MXN",
    20: "CAD",
    21: "AUD",
    22: "NZD",
    23: "CNY",
    24: "INR",
    25: "CLP",
    26: "PEN",
    27: "COP",
    28: "ZAR",
    29: "HKD",
    30: "TWD",
    31: "SAR",
    32: "AED",
    33: "SEK",
    34: "ARS",
    35: "ILS",
    36: "BYN",
    37: "KZT",
    38: "KWD",
    39: "QAR",
    40: "CRC",
    41: "UYU",
    42: "BGN",
    43: "HRK",
    44: "CZK",
    45: "DKK",
    46: "HUF",
    47: "RON",
}


class SteamAdapter(MarketAdapter):
    market_id = "steam"
    label = "Steam"
    capabilities = MarketCapabilities(
        supports_discovery=True,
        supports_full_discovery=True,
        supports_exact_lookup=True,
        supports_history=True,
        supports_sales_14d=True,
    )
    note = "Публичные market-endpoints Steam могут менять формат и требуют кэширования/троттлинга."

    @property
    def fee_pct(self) -> float:
        return self.settings.steam_sell_fee_pct

    @property
    def requests_per_second(self) -> float:
        return self.settings.steam_rps

    def _steam_currency(self) -> str:
        return STEAM_CURRENCY_CODES.get(
            self.settings.steam_currency_code,
            (self.settings.base_currency or "RUB").upper(),
        )

    async def search_items(self, query: str, limit: int) -> list[str]:
        query = query.strip() or ""
        return await self._paged_search_items(
            query=query,
            limit=limit,
            sort_column="price",
            cache_prefix="steam:search",
            ttl=120,
        )

    async def search_all_items(self, limit: int | None = None) -> list[str]:
        return await self._paged_search_items(
            query="",
            limit=limit,
            sort_column="name",
            cache_prefix="steam:fullscan",
            ttl=300,
        )

    async def _paged_search_items(
        self,
        *,
        query: str,
        limit: int | None,
        sort_column: str,
        cache_prefix: str,
        ttl: int,
    ) -> list[str]:
        url = f"{self.settings.steam_market_url}/market/search/render/"
        page_size = max(1, self.settings.full_scan_page_size)
        seen: set[str] = set()
        names: list[str] = []
        start = 0
        total_count: int | None = None

        while True:
            if limit is not None and len(names) >= limit:
                break

            count = page_size
            if limit is not None:
                count = min(count, limit - len(names))
            if count <= 0:
                break

            params = {
                "query": query,
                "appid": self.settings.steam_appid,
                "search_descriptions": 0,
                "sort_column": sort_column,
                "sort_dir": "asc",
                "norender": 1,
                "start": start,
                "count": count,
            }
            try:
                data = await self._get_search_page(
                    url,
                    params=params,
                    cache_key=f"{cache_prefix}:{query}:{start}:{count}",
                    ttl=ttl,
                )
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code if exc.response is not None else None
                if status_code == 429 and names:
                    raise PartialDiscoveryError(
                        f"Steam throttled discovery with 429 at start={start}; using {len(names)} already collected seed items.",
                        names,
                    ) from exc
                raise

            results = data.get("results") or []
            if not results:
                break

            if total_count is None:
                total_count = parse_int_like(data.get("total_count"))

            for name in self._extract_search_names(data, limit=None):
                if name not in seen:
                    seen.add(name)
                    names.append(name)
                    if limit is not None and len(names) >= limit:
                        break

            start += len(results)
            if total_count is not None and start >= total_count:
                break
            if total_count is None and len(results) < count:
                break

        return names

    async def _get_search_page(
        self,
        url: str,
        *,
        params: dict[str, Any],
        cache_key: str,
        ttl: int,
    ) -> dict[str, Any]:
        retries = max(int(self.settings.steam_429_retries or 0), 0)
        for attempt in range(retries + 1):
            try:
                return await self._get_json(url, params=params, cache_key=cache_key, ttl=ttl)
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code if exc.response is not None else None
                if status_code != 429 or attempt >= retries:
                    raise
                await asyncio.sleep(self._retry_after_seconds(exc, attempt))
        raise RuntimeError("unreachable")

    def _retry_after_seconds(self, exc: httpx.HTTPStatusError, attempt: int) -> float:
        retry_after = exc.response.headers.get("Retry-After") if exc.response is not None else None
        if retry_after:
            try:
                return max(float(retry_after), 0.0)
            except ValueError:
                pass
        return max(float(self.settings.steam_429_backoff_seconds or 0.0), 0.0) * (attempt + 1)

    def _extract_search_names(self, payload: dict[str, Any], limit: int | None) -> list[str]:
        results = payload.get("results") or []
        names: list[str] = []
        for item in results:
            name = item.get("hash_name") or item.get("market_hash_name") or item.get("name")
            if name:
                normalized = normalize_item_name(name)
                if normalized:
                    names.append(normalized)
        deduped = list(dict.fromkeys(names))
        return deduped if limit is None else deduped[:limit]

    async def get_quote(self, item_name: str) -> MarketQuote:
        item_name = normalize_item_name(item_name)
        cache_key = f"steam:quote:{item_name}:{self.settings.steam_currency_code}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        try:
            priceoverview = await self._get_json(
                f"{self.settings.steam_market_url}/market/priceoverview/",
                params={
                    "appid": self.settings.steam_appid,
                    "currency": self.settings.steam_currency_code,
                    "country": self.settings.steam_country_code,
                    "market_hash_name": item_name,
                    "format": "json",
                },
                cache_key=f"steam:priceoverview:{item_name}:{self.settings.steam_currency_code}",
                ttl=90,
            )
        except Exception as exc:
            return self.unavailable_quote(item_name, f"Steam priceoverview failed: {exc}")

        history_raw: dict[str, Any] = {}
        history_error = None

        try:
            history_raw = await self._get_json(
                f"{self.settings.steam_market_url}/market/pricehistory/",
                params={
                    "appid": self.settings.steam_appid,
                    "currency": self.settings.steam_currency_code,
                    "country": self.settings.steam_country_code,
                    "market_hash_name": item_name,
                },
                cache_key=f"steam:history:{item_name}:{self.settings.steam_currency_code}",
                ttl=300,
            )
        except Exception as exc:
            history_error = str(exc)

        price = self._parse_steam_money(
            priceoverview.get("lowest_price") or priceoverview.get("median_price")
        )
        history = self._parse_history(history_raw) if history_raw else []
        sales_14d = self._sum_recent_volume(history, 14)

        extra = {
            "median_price": self._parse_steam_money(priceoverview.get("median_price")),
            "volume_field": parse_int_like(priceoverview.get("volume")),
            "success": bool(priceoverview.get("success", True)),
            "steam_currency_code": self.settings.steam_currency_code,
            "steam_currency": self._steam_currency(),
        }
        if history_error:
            extra["history_warning"] = history_error

        if price is None:
            quote = self.unavailable_quote(item_name, "Steam returned no current price for this item.")
            quote.extra.update(extra)
            self.cache.set(cache_key, quote, ttl_seconds=90)
            return quote

        quote = MarketQuote(
            market=self.market_id,
            label=self.label,
            name=item_name,
            normalized_name=normalized_key(item_name),
            price=price,
            currency=self._steam_currency(),
            sell_orders=None,
            sales_14d=sales_14d,
            history=history,
            asks=[PriceLevel(price=price, quantity=1.0)],
            bids=[],
            hold_days=self.settings.default_hold_days,
            fee_pct=self.fee_pct,
            extra=extra,
        )
        self.cache.set(cache_key, quote, ttl_seconds=90)
        return quote

    def _parse_steam_money(self, raw: Any) -> float | None:
        if raw is None:
            return None

        text = str(raw).strip()
        if not text:
            return None

        parsed = parse_money_like(text)
        if parsed is None:
            return None

        if self.settings.steam_currency_code == 5:
            match = re.search(r"(\d[\d\s]*)[.,](\d{2})", text)
            if match:
                whole = re.sub(r"\D", "", match.group(1))
                frac = match.group(2)
                if whole:
                    return float(f"{int(whole)}.{frac}")
                return float(f"0.{frac}")

        return parsed

    def _parse_history(self, payload: dict[str, Any]) -> list[PricePoint]:
        prices = payload.get("prices") or []
        out: list[PricePoint] = []
        for row in prices:
            if not isinstance(row, list) or len(row) < 3:
                continue
            ts = self._parse_steam_time(row[0])
            price = self._parse_steam_money(row[1])
            volume = parse_int_like(row[2])
            if ts is None or price is None:
                continue
            out.append(PricePoint(timestamp=ts, price=price, volume=volume))
        return out

    def _parse_steam_time(self, raw: Any) -> datetime | None:
        text = str(raw).strip()
        if not text:
            return None
        text = text.replace(": +0", "").replace(" +0", "")
        text = re.sub(r"\s+\+\d+$", "", text).strip()
        for fmt in ("%b %d %Y %H", "%b %d %Y %H:%M", "%b %d %Y"):
            try:
                return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None

    def _sum_recent_volume(self, history: list[PricePoint], days: int) -> int | None:
        if not history:
            return None
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        total = 0
        found = False
        for point in history:
            if point.timestamp >= cutoff and point.volume is not None:
                total += point.volume
                found = True
        return total if found else None
