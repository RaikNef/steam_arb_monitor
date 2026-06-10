from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class PricePoint:
    timestamp: datetime
    price: float
    volume: int | None = None


@dataclass(slots=True)
class PriceLevel:
    price: float
    quantity: float = 1.0


@dataclass(slots=True)
class MarketQuote:
    market: str
    label: str
    name: str
    normalized_name: str
    price: float | None
    currency: str = "USD"
    sell_orders: int | None = None
    sales_14d: int | None = None
    history: list[PricePoint] = field(default_factory=list)
    asks: list[PriceLevel] = field(default_factory=list)
    bids: list[PriceLevel] = field(default_factory=list)
    hold_days: int = 0
    fee_pct: float = 0.0
    fetched_at: datetime = field(default_factory=utcnow)
    unavailable_reason: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_available(self) -> bool:
        return self.price is not None and self.unavailable_reason is None


@dataclass(slots=True)
class MarketCapabilities:
    supports_discovery: bool = False
    supports_full_discovery: bool = False
    supports_exact_lookup: bool = True
    supports_history: bool = False
    supports_sales_14d: bool = False
    supports_batch_lookup: bool = False
    supports_orderbook: bool = False


@dataclass(slots=True)
class RouteCostModel:
    buy_fee_pct: float = 0.0
    sell_fee_pct: float = 0.0
    buy_fixed_fee: float = 0.0
    sell_fixed_fee: float = 0.0
    hold_days: int = 0
    min_profit_buffer_pct: float = 0.0
