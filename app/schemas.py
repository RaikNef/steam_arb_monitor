from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class MarketInfo(BaseModel):
    id: str
    label: str
    enabled: bool
    experimental: bool = False
    supports_discovery: bool = False
    supports_full_discovery: bool = False
    supports_exact_lookup: bool = True
    supports_history: bool = False
    supports_sales_14d: bool = False
    supports_batch_lookup: bool = False
    supports_orderbook: bool = False
    note: str | None = None


class ScanRequest(BaseModel):
    buy_markets: list[str] = Field(default_factory=lambda: ["steam"])
    sell_markets: list[str] = Field(default_factory=lambda: ["waxpeer"])
    query: str = Field(default="AK-47", max_length=120)
    explicit_items: list[str] = Field(default_factory=list)
    limit: int = Field(default=200, ge=0, le=20000)
    max_results: int = Field(default=300, ge=0, le=5000)
    profitable_only: bool = False
    min_spread_pct: float = Field(default=0.0, ge=0.0, le=1000.0)
    max_risk_score: float = Field(default=100.0, ge=0.0, le=100.0)
    min_deal_price: float | None = Field(default=None, ge=0.0)
    max_deal_price: float | None = Field(default=None, ge=0.0)
    show_best_pair_only: bool = False
    include_buy_fees: bool = True
    include_sell_fees: bool = True
    scan_scope: Literal["query", "all_seed"] = "query"
    seed_market: str | None = None
    include_anchor_steam: bool = True
    target_quantity: float = Field(default=1.0, ge=0.0001, le=10000.0)
    final_refresh: bool = True
    refresh_top_n: int | None = Field(default=None, ge=0, le=100)


class ScanResponse(BaseModel):
    mode: str
    seed_market: str
    total_items: int
    discovered_items: int = 0
    evaluated_pairs: int = 0
    returned_rows: int = 0
    truncated: bool = False
    scan_scope: str = "query"
    results: list[dict[str, Any]]
    warnings: list[str] = Field(default_factory=list)
