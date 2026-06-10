from __future__ import annotations

from app.config import Settings
from app.models import MarketQuote, RouteCostModel


def _setting_float(settings: Settings, name: str, default: float = 0.0) -> float:
    value = getattr(settings, name, default)
    return float(value or 0.0)


def _market_setting(settings: Settings, market_id: str, suffix: str) -> float:
    return _setting_float(settings, f"{market_id}_{suffix}", 0.0)


def route_cost_model(
    buy_quote: MarketQuote,
    sell_quote: MarketQuote,
    settings: Settings,
    *,
    include_buy_fees: bool = True,
    include_sell_fees: bool = True,
) -> RouteCostModel:
    buy_fee_pct = _market_setting(settings, buy_quote.market, "buy_fee_pct")
    sell_fee_pct = _market_setting(settings, sell_quote.market, "sell_fee_pct")

    if include_buy_fees and buy_fee_pct <= 0:
        buy_fee_pct = float(buy_quote.fee_pct or 0.0)
    if include_sell_fees and sell_fee_pct <= 0:
        sell_fee_pct = float(sell_quote.fee_pct or 0.0)

    if not include_buy_fees:
        buy_fee_pct = 0.0
    if not include_sell_fees:
        sell_fee_pct = 0.0

    return RouteCostModel(
        buy_fee_pct=buy_fee_pct,
        sell_fee_pct=sell_fee_pct,
        buy_fixed_fee=_market_setting(settings, buy_quote.market, "buy_fixed_fee") if include_buy_fees else 0.0,
        sell_fixed_fee=_market_setting(settings, sell_quote.market, "sell_fixed_fee") if include_sell_fees else 0.0,
        hold_days=max(int(buy_quote.hold_days or 0), int(sell_quote.hold_days or 0)),
        min_profit_buffer_pct=float(settings.route_min_profit_buffer_pct or 0.0),
    )
