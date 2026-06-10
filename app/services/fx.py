from __future__ import annotations

from dataclasses import replace
import xml.etree.ElementTree as ET

import httpx

from app.config import Settings
from app.models import MarketQuote, PriceLevel, PricePoint


CBR_DAILY_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
NUMERIC_EXTRA_PRICE_KEYS = ("steam_price", "min", "max", "average", "average7d", "average30d")


class FxService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._rates_to_rub: dict[str, float] | None = None

    @property
    def target_currency(self) -> str:
        return (self.settings.base_currency or "RUB").upper()

    async def _load_cbr_rates(self) -> dict[str, float]:
        if self._rates_to_rub is not None:
            return self._rates_to_rub

        async with httpx.AsyncClient(
            timeout=self.settings.request_timeout_seconds,
            headers={"User-Agent": self.settings.request_user_agent},
        ) as client:
            response = await client.get(CBR_DAILY_URL)
            response.raise_for_status()

        root = ET.fromstring(response.text)
        rates = {"RUB": 1.0}

        for valute in root.findall("Valute"):
            code = (valute.findtext("CharCode") or "").upper().strip()
            if not code:
                continue
            nominal_text = (valute.findtext("Nominal") or "1").strip()
            value_text = (valute.findtext("Value") or "0").replace(",", ".").strip()
            try:
                nominal = int(nominal_text)
                value = float(value_text)
            except ValueError:
                continue
            if nominal <= 0:
                continue
            rates[code] = value / nominal

        self._rates_to_rub = rates
        return rates

    async def get_rate_to_rub(self, currency: str | None) -> float:
        cur = (currency or "RUB").upper()
        if cur == "RUB":
            return 1.0
        if cur == "USD" and self.settings.usd_rub_rate is not None:
            return float(self.settings.usd_rub_rate)

        rates = await self._load_cbr_rates()
        if cur in rates:
            return rates[cur]

        raise ValueError(f"Unsupported currency for RUB conversion: {cur}")

    async def convert_amount(self, amount: float | None, currency: str | None) -> float | None:
        if amount is None:
            return None

        cur = (currency or self.target_currency).upper()
        if cur == self.target_currency:
            return round(float(amount), 4)

        if self.target_currency != "RUB":
            raise ValueError(
                f"Unsupported target currency: {self.target_currency}. "
                "Current implementation normalizes source quotes into RUB."
            )

        rate = await self.get_rate_to_rub(cur)
        return round(float(amount) * rate, 4)

    async def convert_history(self, history: list[PricePoint], currency: str | None) -> list[PricePoint]:
        converted: list[PricePoint] = []
        for point in history:
            new_price = await self.convert_amount(point.price, currency)
            converted.append(replace(point, price=new_price or 0.0))
        return converted

    async def convert_levels(self, levels: list[PriceLevel], currency: str | None) -> list[PriceLevel]:
        converted: list[PriceLevel] = []
        for level in levels:
            new_price = await self.convert_amount(level.price, currency)
            converted.append(replace(level, price=new_price or 0.0))
        return converted

    async def _convert_extra_prices(self, extra: dict[str, object], source_currency: str | None) -> dict[str, object]:
        converted = dict(extra)
        suffix = self.target_currency.lower()
        for key in NUMERIC_EXTRA_PRICE_KEYS:
            value = converted.get(key)
            if isinstance(value, (int, float)):
                converted[f"{key}_{suffix}"] = await self.convert_amount(float(value), source_currency)
        return converted

    async def convert_quote_to_rub(self, quote: MarketQuote) -> MarketQuote:
        extra = await self._convert_extra_prices(dict(quote.extra), quote.currency)
        extra.setdefault("original_price", quote.price)
        extra.setdefault("original_currency", quote.currency)

        new_price = await self.convert_amount(quote.price, quote.currency)
        new_history = await self.convert_history(quote.history, quote.currency)
        new_asks = await self.convert_levels(quote.asks, quote.currency)
        new_bids = await self.convert_levels(quote.bids, quote.currency)

        return replace(
            quote,
            price=new_price,
            currency=self.target_currency,
            history=new_history,
            asks=new_asks,
            bids=new_bids,
            extra=extra,
        )
