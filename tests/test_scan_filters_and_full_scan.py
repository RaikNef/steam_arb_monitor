import asyncio
from datetime import datetime, timedelta, timezone

from app.adapters.errors import PartialDiscoveryError
from app.config import Settings
from app.models import MarketCapabilities, MarketQuote, PricePoint
from app.schemas import ScanRequest
from app.services.scan import ScanService


class QuoteAdapter:
    def __init__(
        self,
        market_id: str,
        label: str,
        *,
        discovery: bool = False,
        full_discovery: bool = False,
        quotes=None,
        items=None,
        batch_size: int = 1,
    ):
        self.market_id = market_id
        self.label = label
        self.capabilities = MarketCapabilities(
            supports_discovery=discovery,
            supports_full_discovery=full_discovery,
            supports_exact_lookup=True,
            supports_history=True,
            supports_sales_14d=True,
            supports_batch_lookup=batch_size > 1,
        )
        self._quotes = quotes or {}
        self._items = items or []
        self.quote_batch_size = batch_size
        self.search_calls = 0
        self.full_search_calls = 0
        self.batch_calls = 0

    async def search_items(self, query: str, limit: int):
        self.search_calls += 1
        return self._items[:limit]

    async def search_all_items(self, limit: int | None = None):
        self.full_search_calls += 1
        return list(self._items if limit is None else self._items[:limit])

    async def get_quote(self, item_name: str):
        return self._quotes[item_name]

    async def get_quotes(self, item_names: list[str]):
        self.batch_calls += 1
        return {item_name: self._quotes[item_name] for item_name in item_names}


class DummyRegistry:
    def __init__(self, adapters):
        self._adapters = adapters

    def get(self, market_id: str):
        return self._adapters[market_id]


def make_quote(market: str, label: str, item: str, price: float) -> MarketQuote:
    now = datetime.now(timezone.utc)
    history = [
        PricePoint(timestamp=now - timedelta(days=offset), price=price * (0.98 + offset * 0.001), volume=10)
        for offset in range(5)
    ]
    return MarketQuote(
        market=market,
        label=label,
        name=item,
        normalized_name=item.casefold(),
        price=price,
        currency='RUB',
        sales_14d=80,
        history=history,
        hold_days=7,
        fee_pct=0.0,
    )


def test_full_seed_scan_and_price_filters_use_search_all_items():
    items = ['Item A', 'Item B']
    steam_quotes = {
        'Item A': make_quote('steam', 'Steam', 'Item A', 100.0),
        'Item B': make_quote('steam', 'Steam', 'Item B', 600.0),
    }
    wax_quotes = {
        'Item A': make_quote('waxpeer', 'WAXPEER', 'Item A', 160.0),
        'Item B': make_quote('waxpeer', 'WAXPEER', 'Item B', 720.0),
    }
    adapters = {
        'steam': QuoteAdapter('steam', 'Steam', discovery=True, full_discovery=True, quotes=steam_quotes, items=items),
        'waxpeer': QuoteAdapter('waxpeer', 'WAXPEER', quotes=wax_quotes),
    }
    service = ScanService(DummyRegistry(adapters), Settings(base_currency='RUB', enable_sqlite_history=False))

    request = ScanRequest(
        buy_markets=['steam'],
        sell_markets=['waxpeer'],
        scan_scope='all_seed',
        limit=0,
        max_results=10,
        min_deal_price=200.0,
    )

    response = asyncio.run(service.scan(request))

    assert adapters['steam'].full_search_calls == 1
    assert adapters['steam'].search_calls == 0
    assert response.discovered_items == 2
    assert response.evaluated_pairs == 2
    assert response.returned_rows == 1
    assert response.results[0]['name'] == 'Item B'
    assert response.results[0]['net_buy'] >= 600.0


def test_scan_service_uses_adapter_batch_lookup():
    items = ['Item A', 'Item B', 'Item C']
    steam_quotes = {item: make_quote('steam', 'Steam', item, 100.0) for item in items}
    wax_quotes = {item: make_quote('waxpeer', 'WAXPEER', item, 150.0) for item in items}
    adapters = {
        'steam': QuoteAdapter('steam', 'Steam', discovery=True, full_discovery=True, quotes=steam_quotes, items=items, batch_size=2),
        'waxpeer': QuoteAdapter('waxpeer', 'WAXPEER', quotes=wax_quotes, batch_size=2),
    }
    service = ScanService(DummyRegistry(adapters), Settings(base_currency='RUB', enable_sqlite_history=False))

    request = ScanRequest(
        buy_markets=['steam'],
        sell_markets=['waxpeer'],
        explicit_items=items,
        max_results=10,
        final_refresh=False,
    )

    response = asyncio.run(service.scan(request))

    assert response.evaluated_pairs == 3
    assert adapters['steam'].batch_calls == 2
    assert adapters['waxpeer'].batch_calls == 2


def test_all_seed_scan_ignores_explicit_items():
    items = ['Seed Item A', 'Seed Item B']
    steam_quotes = {item: make_quote('steam', 'Steam', item, 100.0) for item in items}
    wax_quotes = {item: make_quote('waxpeer', 'WAXPEER', item, 150.0) for item in items}
    adapters = {
        'steam': QuoteAdapter('steam', 'Steam', discovery=True, full_discovery=True, quotes=steam_quotes, items=items),
        'waxpeer': QuoteAdapter('waxpeer', 'WAXPEER', quotes=wax_quotes),
    }
    service = ScanService(DummyRegistry(adapters), Settings(base_currency='RUB', enable_sqlite_history=False))

    request = ScanRequest(
        buy_markets=['steam'],
        sell_markets=['waxpeer'],
        scan_scope='all_seed',
        explicit_items=['Explicit Item'],
        limit=10,
        final_refresh=False,
    )

    response = asyncio.run(service.scan(request))

    assert response.discovered_items == 2
    assert {row['name'] for row in response.results} == set(items)
    assert any('Явный список предметов проигнорирован' in warning for warning in response.warnings)


def test_all_seed_scan_uses_partial_discovery_items_after_429():
    items = ['Seed Item A', 'Seed Item B']
    steam_quotes = {item: make_quote('steam', 'Steam', item, 100.0) for item in items}
    wax_quotes = {item: make_quote('waxpeer', 'WAXPEER', item, 150.0) for item in items}

    class PartialSeedAdapter(QuoteAdapter):
        async def search_all_items(self, limit: int | None = None):
            raise PartialDiscoveryError("Steam throttled discovery with 429; using partial items.", items)

    adapters = {
        'steam': PartialSeedAdapter('steam', 'Steam', discovery=True, full_discovery=True, quotes=steam_quotes, items=items),
        'waxpeer': QuoteAdapter('waxpeer', 'WAXPEER', quotes=wax_quotes),
    }
    service = ScanService(DummyRegistry(adapters), Settings(base_currency='RUB', enable_sqlite_history=False))

    request = ScanRequest(
        buy_markets=['steam'],
        sell_markets=['waxpeer'],
        scan_scope='all_seed',
        limit=100,
        final_refresh=False,
    )

    response = asyncio.run(service.scan(request))

    assert response.discovered_items == 2
    assert response.evaluated_pairs == 2
    assert any('429' in warning for warning in response.warnings)
