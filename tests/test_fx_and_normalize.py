from datetime import datetime, timezone

from app.config import Settings
from app.models import MarketQuote, PricePoint
from app.services.fx import FxService
from app.services.normalize import normalized_key, scale_milli_price


def test_scale_milli_price_scales_known_market_formats():
    assert scale_milli_price(15000, 'USD') == 15.0
    assert scale_milli_price(3573, 'RUB') == 35.73
    assert scale_milli_price(2.1, 'RUB') == 2.1
    assert scale_milli_price('1500', 'USD') == 1.5
    assert scale_milli_price(849, 'USD') == 0.849


def test_fx_service_converts_usd_quote_once_and_preserves_rub():
    settings = Settings(base_currency='RUB', usd_rub_rate=80.0, enable_sqlite_history=False)
    fx = FxService(settings)

    quote_usd = MarketQuote(
        market='waxpeer',
        label='WAXPEER',
        name='AK-47 | Redline (Field-Tested)',
        normalized_name=normalized_key('AK-47 | Redline (Field-Tested)'),
        price=10.0,
        currency='USD',
        history=[PricePoint(timestamp=datetime.now(timezone.utc), price=9.5, volume=1)],
        extra={'steam_price': 12.0},
    )
    converted = fx.convert_quote_to_rub(quote_usd)

    import asyncio
    converted = asyncio.run(converted)
    assert converted.price == 800.0
    assert converted.currency == 'RUB'
    assert converted.history[0].price == 760.0
    assert converted.extra['steam_price_rub'] == 960.0
    assert converted.extra['original_price'] == 10.0
    assert converted.extra['original_currency'] == 'USD'

    quote_rub = MarketQuote(
        market='steam',
        label='Steam',
        name='AK-47 | Redline (Field-Tested)',
        normalized_name=normalized_key('AK-47 | Redline (Field-Tested)'),
        price=1500.0,
        currency='RUB',
    )
    converted_rub = asyncio.run(fx.convert_quote_to_rub(quote_rub))
    assert converted_rub.price == 1500.0
    assert converted_rub.currency == 'RUB'
