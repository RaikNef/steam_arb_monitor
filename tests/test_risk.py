from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.models import MarketQuote, PricePoint
from app.services.normalize import normalize_item_name
from app.services.risk import evaluate_pair, project_hold_price


def quote(label: str, price: float, history_prices: list[float]):
    now = datetime.now(timezone.utc)
    history = [
        PricePoint(timestamp=now - timedelta(days=index), price=value, volume=5)
        for index, value in enumerate(history_prices)
    ]
    return MarketQuote(
        market=label.lower(),
        label=label,
        name=normalize_item_name("AK-47 | Redline (Field-Tested)"),
        normalized_name=normalize_item_name("AK-47 | Redline (Field-Tested)").casefold(),
        price=price,
        sales_14d=70,
        history=history,
        hold_days=7,
    )


def test_project_hold_price_is_conservative_for_spike():
    sell = quote("Steam", 14.0, [10.0, 10.2, 10.1, 10.0, 9.9, 10.1, 10.0, 10.2])
    projected = project_hold_price(sell, None, 7)
    assert projected is not None
    assert projected < sell.price


def test_evaluate_pair_marks_price_spike():
    settings = Settings(enable_sqlite_history=False)
    cheap = quote("WAXPEER", 8.0, [8.0, 8.0, 8.1, 7.9, 8.0])
    expensive = quote("Steam", 14.0, [10.0, 10.2, 10.1, 10.0, 9.9, 10.1, 10.0, 10.2])
    row = evaluate_pair(cheap, expensive, expensive, settings)
    assert row["risk_score"] is not None
    assert "price_spike" in row["flags"]
