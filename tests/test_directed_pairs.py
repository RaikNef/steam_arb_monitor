from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.models import MarketQuote, PriceLevel, PricePoint
from app.schemas import ScanRequest
from app.services.risk import evaluate_directed_pair
from app.services.scan import ScanService


class DummyAdapter:
    def __init__(self, market_id: str, label: str, discovery: bool = False):
        self.market_id = market_id
        self.label = label
        self.capabilities = type('Caps', (), {'supports_discovery': discovery})()

    async def search_items(self, query: str, limit: int):
        return [query]


class DummyRegistry:
    def __init__(self):
        self._adapters = {
            'steam': DummyAdapter('steam', 'Steam', discovery=True),
            'waxpeer': DummyAdapter('waxpeer', 'WAXPEER'),
        }

    def get(self, market_id: str):
        return self._adapters[market_id]


def quote(label: str, market: str, price: float, history_prices: list[float], fee_pct: float = 0.0):
    now = datetime.now(timezone.utc)
    history = [
        PricePoint(timestamp=now - timedelta(days=index), price=value, volume=5)
        for index, value in enumerate(history_prices)
    ]
    return MarketQuote(
        market=market,
        label=label,
        name='AK-47 | Redline (Field-Tested)',
        normalized_name='ak-47 | redline (field-tested)',
        price=price,
        sales_14d=70,
        history=history,
        hold_days=7,
        fee_pct=fee_pct,
    )


def test_evaluate_directed_pair_respects_explicit_buy_and_sell():
    settings = Settings(enable_sqlite_history=False)
    buy = quote('Steam', 'steam', 14.0, [14.0, 13.8, 13.9], fee_pct=0.05)
    sell = quote('WAXPEER', 'waxpeer', 10.0, [10.0, 10.1, 9.9], fee_pct=0.10)

    row = evaluate_directed_pair(buy, sell, buy, settings)

    assert row['buy_market'] == 'steam'
    assert row['sell_market'] == 'waxpeer'
    assert row['buy_price'] == 14.0
    assert row['sell_price'] == 10.0
    assert row['net_profit_now'] < 0


def test_scan_service_rejects_steam_on_both_sides():
    service = ScanService(DummyRegistry(), Settings(enable_sqlite_history=False))
    request = ScanRequest(
        buy_markets=['steam'],
        sell_markets=['steam', 'waxpeer'],
        explicit_items=['AK-47 | Redline (Field-Tested)'],
    )

    import asyncio
    response = asyncio.run(service.scan(request))

    assert response.total_items == 0
    assert any('Steam нельзя одновременно' in warning for warning in response.warnings)


def test_evaluate_directed_pair_uses_orderbook_depth_and_route_costs():
    settings = Settings(
        enable_sqlite_history=False,
        steam_buy_fee_pct=0.01,
        waxpeer_sell_fee_pct=0.02,
    )
    buy = quote('Steam', 'steam', 10.0, [10.0, 10.0, 10.0])
    sell = quote('WAXPEER', 'waxpeer', 13.0, [13.0, 13.0, 13.0])
    buy.asks.extend([PriceLevel(price=10.0, quantity=1), PriceLevel(price=12.0, quantity=1)])
    sell.bids.extend([PriceLevel(price=14.0, quantity=1), PriceLevel(price=12.0, quantity=1)])

    row = evaluate_directed_pair(buy, sell, buy, settings, target_quantity=2)

    assert row['buy_vwap'] == 11.0
    assert row['sell_vwap'] == 13.0
    assert row['executable_qty'] == 2
    assert row['buy_fee'] == 0.22
    assert row['sell_fee'] == 0.52
    assert row['net_profit_now'] == 3.26
