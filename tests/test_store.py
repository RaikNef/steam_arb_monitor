from datetime import datetime, timezone

from app.models import MarketQuote, PriceLevel, PricePoint
from app.services.store import ScanStore


def test_scan_store_round_trips_quotes_and_scan_rows():
    store = ScanStore(":memory:")
    quote = MarketQuote(
        market="waxpeer",
        label="WAXPEER",
        name="AK-47 | Redline (Field-Tested)",
        normalized_name="ak-47 | redline (field-tested)",
        price=100.0,
        currency="RUB",
        history=[PricePoint(timestamp=datetime.now(timezone.utc), price=95.0, volume=2)],
        asks=[PriceLevel(price=100.0, quantity=1)],
        bids=[PriceLevel(price=99.0, quantity=1)],
    )

    store.record_quote(quote)
    cached = store.get_quote("waxpeer", "AK-47 | Redline (Field-Tested)", max_age_seconds=60)
    scan_id = store.record_scan(
        scan_scope="query",
        seed_market="steam",
        discovered_items=1,
        evaluated_pairs=1,
        returned_rows=1,
        warnings=[],
        rows=[{"name": quote.name, "buy_market": "waxpeer", "sell_market": "steam", "hold_adjusted_profit": 10.0}],
    )
    store.close()

    assert cached is not None
    assert cached.price == 100.0
    assert cached.asks[0].price == 100.0
    assert scan_id == 1
