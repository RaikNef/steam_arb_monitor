from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="ARB_",
        case_sensitive=False,
        extra="ignore",
    )

    base_currency: str = "RUB"
    steam_appid: int = 730
    steam_currency_code: int = 5
    steam_country_code: str = "RU"

    default_hold_days: int = 7
    request_timeout_seconds: float = 15.0
    max_concurrent_requests: int = 8
    cache_ttl_seconds: int = 180
    quote_freshness_seconds: int = 120
    full_scan_page_size: int = 100
    steam_429_retries: int = 2
    steam_429_backoff_seconds: float = 8.0
    quote_batch_size: int = 50
    sqlite_path: str = "arb_monitor.sqlite3"
    enable_sqlite_history: bool = True
    final_refresh_top_n: int = 5

    steam_market_url: str = "https://steamcommunity.com"
    waxpeer_api_url: str = "https://api.waxpeer.com"
    market_csgo_api_url: str = "https://market.csgo.com"
    csmoney_market_url: str = "https://cs.money/market/buy/"

    request_user_agent: str = "SteamArbMonitor/0.1 (+https://localhost)"
    seed_fallback_market: str = "steam"

    waxpeer_api_key: str | None = None
    market_csgo_api_key: str | None = None
    enable_experimental_csmoney: bool = False
    usd_rub_rate: float | None = None

    steam_buy_fee_pct: float = 0.0
    steam_sell_fee_pct: float = 0.0
    steam_buy_fixed_fee: float = 0.0
    steam_sell_fixed_fee: float = 0.0
    waxpeer_buy_fee_pct: float = 0.0
    waxpeer_sell_fee_pct: float = 0.0
    waxpeer_buy_fixed_fee: float = 0.0
    waxpeer_sell_fixed_fee: float = 0.0
    market_csgo_buy_fee_pct: float = 0.0
    market_csgo_sell_fee_pct: float = 0.0
    market_csgo_buy_fixed_fee: float = 0.0
    market_csgo_sell_fixed_fee: float = 0.0
    route_min_profit_buffer_pct: float = 0.0

    steam_rps: float = 2.0
    waxpeer_rps: float = 3.0
    market_csgo_rps: float = 4.5
    csmoney_rps: float = 0.5

    risk_spike_threshold_pct: float = 12.0
    risk_min_sales_14d: int = 20
    risk_high_spread_pct: float = 35.0
    risk_stale_quote_seconds: int = 180
    risk_low_depth_qty: float = 1.0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
