from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from statistics import mean, median, pstdev
from typing import Any

from app.config import Settings
from app.models import MarketQuote, PriceLevel, PricePoint
from app.services.costs import route_cost_model


def recent_points(history: Iterable[PricePoint], days: int) -> list[PricePoint]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return [point for point in history if point.timestamp >= cutoff]


def median_price(history: Iterable[PricePoint], days: int = 14) -> float | None:
    points = recent_points(history, days)
    prices = [point.price for point in points]
    return median(prices) if prices else None


def volatility_ratio(history: Iterable[PricePoint], days: int = 14) -> float | None:
    points = recent_points(history, days)
    prices = [point.price for point in points]
    if len(prices) < 2:
        return None
    avg = mean(prices)
    if avg <= 0:
        return None
    return pstdev(prices) / avg


def sales_last_days(quote: MarketQuote, days: int = 14) -> int | None:
    if quote.sales_14d is not None:
        return quote.sales_14d
    if quote.history:
        points = recent_points(quote.history, days)
        if not points:
            return 0
        explicit_vol = [point.volume for point in points if point.volume is not None]
        if explicit_vol:
            return sum(explicit_vol)
        return len(points)
    return None


def quote_age_seconds(quote: MarketQuote | None) -> float | None:
    if quote is None:
        return None
    fetched_at = quote.fetched_at
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    return max((datetime.now(timezone.utc) - fetched_at.astimezone(timezone.utc)).total_seconds(), 0.0)


def total_level_quantity(levels: list[PriceLevel]) -> float | None:
    if not levels:
        return None
    return round(sum(max(level.quantity, 0.0) for level in levels), 4)


def execution_vwap(levels: list[PriceLevel], target_quantity: float, *, reverse: bool = False) -> tuple[float | None, float]:
    target = max(float(target_quantity or 0.0), 0.0)
    if target <= 0:
        return None, 0.0
    usable = [level for level in levels if level.price > 0 and level.quantity > 0]
    if not usable:
        return None, 0.0
    usable.sort(key=lambda level: level.price, reverse=reverse)

    remaining = target
    notional = 0.0
    filled = 0.0
    for level in usable:
        take = min(remaining, level.quantity)
        notional += level.price * take
        filled += take
        remaining -= take
        if remaining <= 0:
            break

    if filled <= 0:
        return None, 0.0
    return round(notional / filled, 4), round(filled, 4)


def synthetic_levels(price: float | None, quantity: float) -> list[PriceLevel]:
    if price is None or price <= 0:
        return []
    return [PriceLevel(price=price, quantity=max(quantity, 1.0))]


def project_hold_price(sell_quote: MarketQuote, anchor_quote: MarketQuote | None, hold_days: int) -> float | None:
    if sell_quote.price is None:
        return None
    if hold_days <= 0:
        return sell_quote.price

    source = sell_quote if sell_quote.history else anchor_quote
    if source is None or not source.history:
        return sell_quote.price

    med14 = median_price(source.history, 14)
    med7 = median_price(source.history, 7) or med14
    points14 = recent_points(source.history, 14)
    if med14 is None or not points14:
        return sell_quote.price

    prices = [point.price for point in points14]
    current_reference = source.price or sell_quote.price
    recent3 = [point.price for point in points14 if point.timestamp >= datetime.now(timezone.utc) - timedelta(days=3)]
    previous7 = [
        point.price
        for point in points14
        if datetime.now(timezone.utc) - timedelta(days=10) <= point.timestamp < datetime.now(timezone.utc) - timedelta(days=3)
    ]

    projected = min(sell_quote.price, med7 or med14)
    if current_reference > med14 * 1.12:
        projected = min(projected, med14)
    if recent3 and previous7 and mean(recent3) < mean(previous7):
        projected = min(projected, mean(recent3))
    if len(prices) >= 5:
        projected = min(projected, mean(sorted(prices)[: max(3, len(prices) // 3)]))
    return round(max(projected, 0.0), 4)


def evaluate_pair(
    market_a: MarketQuote,
    market_b: MarketQuote,
    anchor_quote: MarketQuote | None,
    settings: Settings,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "market_a": market_a.market,
        "market_a_label": market_a.label,
        "market_b": market_b.market,
        "market_b_label": market_b.label,
        "market_a_price": market_a.price,
        "market_b_price": market_b.price,
        "market_a_sales_14d": sales_last_days(market_a, 14),
        "market_b_sales_14d": sales_last_days(market_b, 14),
        "market_a_sell_orders": market_a.sell_orders,
        "market_b_sell_orders": market_b.sell_orders,
        "a_to_b_abs": None,
        "a_to_b_pct": None,
        "abs_diff": None,
        "diff_pct": None,
        "buy_on": None,
        "sell_on": None,
        "buy_price": None,
        "sell_price": None,
        "net_profit_now": None,
        "hold_adjusted_sell_price": None,
        "hold_adjusted_profit": None,
        "risk_score": None,
        "risk_label": None,
        "flags": [],
        "recommendation": None,
        "anchor_steam_price": anchor_quote.price if anchor_quote and anchor_quote.is_available else None,
        "anchor_steam_sales_14d": sales_last_days(anchor_quote, 14) if anchor_quote else None,
    }

    if not market_a.is_available or not market_b.is_available:
        row["flags"] = [flag for flag in [market_a.unavailable_reason, market_b.unavailable_reason] if flag]
        row["recommendation"] = "missing_data"
        return row

    if market_a.price is None or market_b.price is None or market_a.price <= 0 or market_b.price <= 0:
        row["flags"] = ["bad_price"]
        row["recommendation"] = "missing_data"
        return row

    row["a_to_b_abs"] = round(market_b.price - market_a.price, 4)
    row["a_to_b_pct"] = round(((market_b.price - market_a.price) / market_a.price) * 100, 2)
    row["abs_diff"] = round(abs(market_a.price - market_b.price), 4)
    row["diff_pct"] = round((abs(market_a.price - market_b.price) / min(market_a.price, market_b.price)) * 100, 2)

    buy_quote, sell_quote = (market_a, market_b) if market_a.price <= market_b.price else (market_b, market_a)
    row["buy_on"] = buy_quote.label
    row["sell_on"] = sell_quote.label
    row["buy_price"] = round(buy_quote.price, 4)
    row["sell_price"] = round(sell_quote.price, 4)

    buy_cost_now = buy_quote.price * (1.0 + buy_quote.fee_pct)
    sell_net_now = sell_quote.price * (1.0 - sell_quote.fee_pct)
    net_profit_now = sell_net_now - buy_cost_now
    row["net_profit_now"] = round(net_profit_now, 4)

    hold_days = max(buy_quote.hold_days, sell_quote.hold_days)
    projected_sell = project_hold_price(sell_quote, anchor_quote, hold_days)
    if projected_sell is None:
        projected_sell = sell_quote.price
    hold_profit = (projected_sell * (1.0 - sell_quote.fee_pct)) - buy_cost_now
    row["hold_adjusted_sell_price"] = round(projected_sell, 4)
    row["hold_adjusted_profit"] = round(hold_profit, 4)

    flags: list[str] = []
    risk_score = 0

    if hold_days > 0:
        flags.append(f"hold_{hold_days}d")
        risk_score += 10

    anchor = anchor_quote if anchor_quote and anchor_quote.is_available else sell_quote
    anchor_med14 = median_price(anchor.history, 14) if anchor.history else None
    anchor_volatility = volatility_ratio(anchor.history, 14) if anchor.history else None
    anchor_sales = sales_last_days(anchor, 14)
    anchor_current = anchor.price if anchor and anchor.price is not None else sell_quote.price

    if anchor_med14 and anchor_current > anchor_med14 * (1 + settings.risk_spike_threshold_pct / 100):
        flags.append("price_spike")
        risk_score += 30

    if anchor_volatility is not None and anchor_volatility > 0.12:
        flags.append("volatile")
        risk_score += 20

    if anchor_sales is not None and anchor_sales < settings.risk_min_sales_14d:
        flags.append("low_liquidity")
        risk_score += 25

    if hold_profit <= 0:
        flags.append("hold_kills_profit")
        risk_score += 30

    if row["diff_pct"] is not None and row["diff_pct"] >= settings.risk_high_spread_pct:
        flags.append("large_spread")
        risk_score += 10

    if market_a.sales_14d is None or market_b.sales_14d is None:
        flags.append("partial_volume_data")
        risk_score += 5

    risk_score = min(risk_score, 100)
    row["risk_score"] = risk_score
    row["risk_label"] = (
        "low"
        if risk_score < 25
        else "medium"
        if risk_score < 50
        else "high"
        if risk_score < 75
        else "very_high"
    )
    row["flags"] = flags
    row["recommendation"] = (
        "skip"
        if hold_profit <= 0 or risk_score >= 60
        else "watch"
        if risk_score >= 35
        else "candidate"
    )
    return row


def evaluate_directed_pair(
    buy_quote: MarketQuote,
    sell_quote: MarketQuote,
    anchor_quote: MarketQuote | None,
    settings: Settings,
    *,
    include_buy_fees: bool = True,
    include_sell_fees: bool = True,
    target_quantity: float = 1.0,
) -> dict[str, Any]:
    target_quantity = max(float(target_quantity or 1.0), 0.0001)
    row: dict[str, Any] = {
        "buy_market": buy_quote.market,
        "buy_market_label": buy_quote.label,
        "sell_market": sell_quote.market,
        "sell_market_label": sell_quote.label,
        "buy_price": buy_quote.price,
        "sell_price": sell_quote.price,
        "buy_sales_14d": sales_last_days(buy_quote, 14),
        "sell_sales_14d": sales_last_days(sell_quote, 14),
        "buy_sell_orders": buy_quote.sell_orders,
        "sell_sell_orders": sell_quote.sell_orders,
        "target_quantity": target_quantity,
        "executable_qty": None,
        "buy_vwap": None,
        "sell_vwap": None,
        "buy_depth_qty": total_level_quantity(buy_quote.asks),
        "sell_depth_qty": total_level_quantity(sell_quote.bids) if sell_quote.bids else total_level_quantity(sell_quote.asks),
        "slippage_pct": None,
        "liquidity_score": None,
        "data_age_seconds": None,
        "abs_diff": None,
        "diff_pct": None,
        "buy_fee_pct": None,
        "sell_fee_pct": None,
        "buy_fee": None,
        "sell_fee": None,
        "route_fixed_fees": None,
        "gross_buy": None,
        "gross_sell": None,
        "net_buy": None,
        "net_sell_now": None,
        "net_profit_now": None,
        "profit_pct": None,
        "hold_adjusted_sell_price": None,
        "hold_adjusted_profit": None,
        "hold_profit_pct": None,
        "risk_score": None,
        "risk_label": None,
        "risk_components": {},
        "flags": [],
        "recommendation": None,
        "final_refresh_status": "not_requested",
        "anchor_steam_price": anchor_quote.price if anchor_quote and anchor_quote.is_available else None,
        "anchor_steam_sales_14d": sales_last_days(anchor_quote, 14) if anchor_quote else None,
    }

    if not buy_quote.is_available or not sell_quote.is_available:
        row["flags"] = [flag for flag in [buy_quote.unavailable_reason, sell_quote.unavailable_reason] if flag]
        row["recommendation"] = "missing_data"
        return row

    if buy_quote.price is None or sell_quote.price is None or buy_quote.price <= 0 or sell_quote.price <= 0:
        row["flags"] = ["bad_price"]
        row["recommendation"] = "missing_data"
        return row

    buy_levels = buy_quote.asks or synthetic_levels(buy_quote.price, target_quantity)
    sell_levels = sell_quote.bids or synthetic_levels(sell_quote.price, target_quantity)
    buy_vwap, buy_filled_qty = execution_vwap(buy_levels, target_quantity)
    sell_vwap, sell_filled_qty = execution_vwap(sell_levels, target_quantity, reverse=True)
    executable_qty = round(min(target_quantity, buy_filled_qty, sell_filled_qty), 4)

    if buy_vwap is None or sell_vwap is None:
        row["flags"] = ["not_executable"]
        row["risk_score"] = 100
        row["risk_label"] = "very_high"
        row["risk_components"] = {"liquidity_risk": 100}
        row["recommendation"] = "not_executable"
        return row

    spread = sell_vwap - buy_vwap
    row["abs_diff"] = round(spread, 4)
    row["diff_pct"] = round((spread / buy_vwap) * 100, 2)
    row["buy_price"] = round(buy_vwap, 4)
    row["sell_price"] = round(sell_vwap, 4)
    row["buy_vwap"] = round(buy_vwap, 4)
    row["sell_vwap"] = round(sell_vwap, 4)
    row["executable_qty"] = executable_qty
    row["liquidity_score"] = round(min(executable_qty / target_quantity, 1.0) * 100, 2)

    if buy_quote.price and buy_quote.price > 0:
        row["slippage_pct"] = round(((buy_vwap - buy_quote.price) / buy_quote.price) * 100, 2)

    route = route_cost_model(
        buy_quote,
        sell_quote,
        settings,
        include_buy_fees=include_buy_fees,
        include_sell_fees=include_sell_fees,
    )
    row["buy_fee_pct"] = route.buy_fee_pct
    row["sell_fee_pct"] = route.sell_fee_pct

    gross_buy = buy_vwap * executable_qty
    gross_sell = sell_vwap * executable_qty
    buy_fee = gross_buy * route.buy_fee_pct + route.buy_fixed_fee
    sell_fee = gross_sell * route.sell_fee_pct + route.sell_fixed_fee
    net_buy = gross_buy + buy_fee
    net_sell_now = gross_sell - sell_fee
    net_profit_now = net_sell_now - net_buy

    row["gross_buy"] = round(gross_buy, 4)
    row["gross_sell"] = round(gross_sell, 4)
    row["buy_fee"] = round(buy_fee, 4)
    row["sell_fee"] = round(sell_fee, 4)
    row["route_fixed_fees"] = round(route.buy_fixed_fee + route.sell_fixed_fee, 4)
    row["net_buy"] = round(net_buy, 4)
    row["net_sell_now"] = round(net_sell_now, 4)
    row["net_profit_now"] = round(net_profit_now, 4)
    row["profit_pct"] = round((net_profit_now / net_buy) * 100, 2) if net_buy > 0 else None

    hold_days = route.hold_days
    projected_sell = project_hold_price(sell_quote, anchor_quote, hold_days)
    if projected_sell is None:
        projected_sell = sell_vwap
    projected_sell = min(projected_sell, sell_vwap)
    hold_gross_sell = projected_sell * executable_qty
    hold_sell_fee = hold_gross_sell * route.sell_fee_pct + route.sell_fixed_fee
    hold_profit = (hold_gross_sell - hold_sell_fee) - net_buy
    row["hold_adjusted_sell_price"] = round(projected_sell, 4)
    row["hold_adjusted_profit"] = round(hold_profit, 4)
    row["hold_profit_pct"] = round((hold_profit / net_buy) * 100, 2) if net_buy > 0 else None

    flags: list[str] = []
    price_risk = 0
    liquidity_risk = 0
    freshness_risk = 0
    route_risk = 0

    if hold_days > 0:
        flags.append(f"hold_{hold_days}d")
        route_risk += 10

    anchor = anchor_quote if anchor_quote and anchor_quote.is_available else sell_quote
    anchor_med14 = median_price(anchor.history, 14) if anchor.history else None
    anchor_volatility = volatility_ratio(anchor.history, 14) if anchor.history else None
    anchor_sales = sales_last_days(anchor, 14)
    anchor_current = anchor.price if anchor and anchor.price is not None else sell_quote.price

    if anchor_med14 and anchor_current > anchor_med14 * (1 + settings.risk_spike_threshold_pct / 100):
        flags.append("price_spike")
        price_risk += 30

    if anchor_volatility is not None and anchor_volatility > 0.12:
        flags.append("volatile")
        price_risk += 20

    if anchor_sales is not None and anchor_sales < settings.risk_min_sales_14d:
        flags.append("low_liquidity")
        liquidity_risk += 25

    min_profit_buffer = net_buy * (route.min_profit_buffer_pct / 100.0)
    if hold_profit <= min_profit_buffer:
        flags.append("hold_kills_profit")
        route_risk += 30

    if row["diff_pct"] is not None and abs(row["diff_pct"]) >= settings.risk_high_spread_pct:
        flags.append("large_spread")
        price_risk += 10

    if buy_quote.sales_14d is None or sell_quote.sales_14d is None:
        flags.append("partial_volume_data")
        liquidity_risk += 5

    if executable_qty < target_quantity:
        flags.append("not_executable")
        liquidity_risk += 40
    elif executable_qty <= settings.risk_low_depth_qty:
        flags.append("low_depth")
        liquidity_risk += 15

    if not buy_quote.asks or not sell_quote.bids:
        flags.append("partial_orderbook_data")
        liquidity_risk += 10

    ages = [age for age in [quote_age_seconds(buy_quote), quote_age_seconds(sell_quote), quote_age_seconds(anchor_quote)] if age is not None]
    data_age_seconds = max(ages) if ages else None
    row["data_age_seconds"] = round(data_age_seconds, 2) if data_age_seconds is not None else None
    if data_age_seconds is not None and data_age_seconds > settings.risk_stale_quote_seconds:
        flags.append("stale_quote")
        freshness_risk += 20

    risk_components = {
        "price_risk": min(price_risk, 100),
        "liquidity_risk": min(liquidity_risk, 100),
        "freshness_risk": min(freshness_risk, 100),
        "route_risk": min(route_risk, 100),
    }
    risk_score = min(sum(risk_components.values()), 100)

    row["risk_score"] = risk_score
    row["risk_label"] = (
        "low"
        if risk_score < 25
        else "medium"
        if risk_score < 50
        else "high"
        if risk_score < 75
        else "very_high"
    )
    row["risk_components"] = risk_components
    row["flags"] = flags
    row["recommendation"] = (
        "not_executable"
        if executable_qty < target_quantity
        else "needs_refresh"
        if "stale_quote" in flags and hold_profit > min_profit_buffer and risk_score < 60
        else
        "skip"
        if hold_profit <= min_profit_buffer or risk_score >= 60
        else "watch"
        if risk_score >= 35
        else "candidate"
    )
    return row
