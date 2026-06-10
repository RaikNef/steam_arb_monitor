from app.adapters.steam import SteamAdapter
from app.config import Settings
from app.adapters.errors import PartialDiscoveryError

import httpx


class CappedSteamAdapter(SteamAdapter):
    def __init__(self):
        super().__init__(Settings(enable_sqlite_history=False, full_scan_page_size=100), client=None)
        self.calls = []

    async def _get_json(self, url, *, params=None, cache_key=None, ttl=None):
        start = int(params["start"])
        count = min(10, 25 - start)
        self.calls.append((start, params["count"]))
        return {
            "total_count": 25,
            "results": [
                {"hash_name": f"Item {index:02d}"}
                for index in range(start, start + count)
            ],
        }


def test_steam_full_scan_continues_when_endpoint_caps_page_size():
    import asyncio

    adapter = CappedSteamAdapter()
    names = asyncio.run(adapter.search_all_items(25))

    assert len(names) == 25
    assert adapter.calls == [(0, 25), (10, 15), (20, 5)]


class ThrottledSteamAdapter(SteamAdapter):
    def __init__(self):
        super().__init__(
            Settings(
                enable_sqlite_history=False,
                full_scan_page_size=10,
                steam_429_retries=0,
            ),
            client=None,
        )

    async def _get_json(self, url, *, params=None, cache_key=None, ttl=None):
        start = int(params["start"])
        if start >= 20:
            request = httpx.Request("GET", url)
            response = httpx.Response(429, request=request)
            raise httpx.HTTPStatusError("Too Many Requests", request=request, response=response)
        return {
            "total_count": 100,
            "results": [
                {"hash_name": f"Item {index:02d}"}
                for index in range(start, start + 10)
            ],
        }


def test_steam_full_scan_returns_partial_items_on_429():
    import asyncio

    adapter = ThrottledSteamAdapter()
    try:
        asyncio.run(adapter.search_all_items(100))
    except PartialDiscoveryError as exc:
        assert len(exc.items) == 20
        assert "429" in str(exc)
    else:
        raise AssertionError("Expected PartialDiscoveryError")
