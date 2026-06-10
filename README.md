# Steam / CS2 market spread scanner

Это готовый scaffold веб-приложения на Python для сравнения цен между несколькими площадками по одной и той же номенклатуре предметов.

Что уже есть:

- FastAPI backend + простой frontend без внешних JS-фреймворков.
- Сравнение двух площадок в таблице.
- Режимы `pair`, `one_to_many`, `one_to_any`.
- Сортировка по любому столбцу на фронте.
- Подсчёт:
  - цены на площадке A / B,
  - абсолютной и процентной разницы,
  - примерного направления сделки (`buy_on` / `sell_on`),
  - `hold_adjusted_profit`, если на 7 дней держать позицию опасно.
- Safety-слой против типовых ловушек:
  - price spike,
  - low liquidity,
  - volatility,
  - hold kills profit,
  - partial volume data.

## Что реально подключено

### Steam

Работает как seed market и как anchor для safety-анализа.

Используется для:

- discovery по query,
- `priceoverview`/`pricehistory`,
- подсчёта 14d-sales там, где это возможно.

### WAXPEER

Есть коннектор по API. Для точного `lookup by item name` нужен `ARB_WAXPEER_API_KEY`.

Сейчас в scaffold:

- best listing price,
- количество листингов,
- 14d-sales нет, потому что name-based history у них в API сейчас отключена.

### market.csgo.com

Есть коннектор по API. Для точных запросов нужен `ARB_MARKET_CSGO_API_KEY`.

Сейчас в scaffold:

- лучшая цена,
- примерное число активных офферов,
- history по item hash,
- 14d-sales как количество sales points в истории за 14 дней.

### CS.MONEY

Оставлен **только placeholder**. Я специально не добавлял “серый” обход через скрытую автоматизацию, потому что у площадки после обновлений Steam маркет завязан на browser extension и session cookies.

Если тебе нужен именно CS.MONEY в проде, лучше сделать отдельный `Playwright`-коннектор в своей среде с **собственной авторизованной сессией** и заранее проверить ToS.

## Как запустить

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --app-dir .
```

После этого открой:

```text
http://127.0.0.1:8000
```

## Минимальная настройка `.env`

```env
ARB_BASE_CURRENCY=RUB
ARB_STEAM_CURRENCY_CODE=5
ARB_STEAM_COUNTRY_CODE=RU
ARB_WAXPEER_API_KEY=your_key_here
ARB_MARKET_CSGO_API_KEY=your_key_here
```

По умолчанию проект теперь приводит все доступные котировки к RUB. Для WAXPEER исходная цена остаётся в USD внутри адаптера и конвертируется в RUB уже в FX-слое. Если не задавать ручной `ARB_USD_RUB_RATE`, будет использоваться дневной курс ЦБ РФ.

## Как сканировать

### 1. Pair

Выбираешь `market A` и `market B`.

- Если в `explicit items` что-то есть — сканируются эти предметы.
- Иначе берётся `query`, по нему Steam отдаёт seed-список предметов.
- По каждому предмету делаются точные lookup-запросы в выбранные площадки.

### 2. One to many

Выбираешь базовую площадку и список target-площадок.

- Для каждого предмета строится строка на каждую target-площадку.

### 3. One to any

Выбираешь базовую площадку и список target-площадок.

- Для каждого предмета остаётся лучший target по `hold_adjusted_profit`.

## Почему seed market сейчас Steam

У Steam в этом прототипе есть удобный discovery по query. У сторонних API ситуация хуже:

- partial search либо отсутствует,
- либо требует большие snapshot-файлы,
- либо уходит в partner / limited usage,
- либо становится хрупким HTML/browser automation.

Поэтому safest way для первого релиза — брать universe предметов из Steam или из твоего явного watchlist.

## Где дописать логику дальше

- `app/adapters/csmoney.py` — кастомный CS.MONEY connector.
- `app/services/risk.py` — усложнение anti-pump / anti-error модели.
- `app/services/scan.py` — планировщик full-market scan, батчи, watchlists, prefilters.
- `app/static/app.js` — дополнительные фильтры, автообновление, экспорт CSV.

## Что я бы добавил следующим шагом

1. SQLite/Postgres для кэша и истории сканов.
2. Фоновые джобы по watchlist.
3. Реальные fee models по каждой площадке.
4. Нормализацию phase/sticker-aware предметов.
5. Отдельный risk score на основе Steam anchor + target market orderbook.


## Что добавлено в этой версии

- **Directed buy/sell** интерфейс с отдельными блоками **Buy markets** и **Sell markets**.
- **Быстрые пресеты** для двух основных сценариев:
  - покупка на маркетах → продажа в Steam;
  - покупка в Steam → продажа на маркетах.
- **Full seed scan**: можно просканировать весь universe seed-market (сейчас лучше всего работает со Steam) и найти лучшие сделки по всем предметам.
- **Фильтр по бюджету входа**: минимальная и максимальная цена входа (`net buy`).
- **Ограничение выдачи**: можно ограничить число строк в таблице, чтобы интерфейс оставался быстрым.
- **Экспорт CSV** из текущей выдачи.
- **Локальное сохранение UI-состояния**: выбранные маркеты и фильтры восстанавливаются после перезагрузки страницы.
- **Расширенная статистика**: отдельно показываются размер universe, число оценённых пар и лучшая найденная сделка.

## Что изменилось в development-инкременте

- Сканер теперь уважает per-market RPS-настройки и умеет делать batch lookup там, где адаптер это поддерживает.
- Котировки и scan results сохраняются в SQLite (`ARB_SQLITE_PATH`), поэтому можно строить историю и не дергать API повторно без необходимости.
- Расчёт сделки стал route-aware: отдельно считаются buy/sell fee, fixed fees, `gross_buy`, `gross_sell`, `net_buy`, `net_sell_now`.
- Добавлен orderbook-aware слой: `target_quantity`, VWAP, executable quantity, liquidity score и slippage.
- Risk score разделён на компоненты: price, liquidity, freshness и route risk.
- Top-N результатов можно принудительно перечитать перед показом через final refresh.

Новые полезные `.env`-настройки:

```env
ARB_QUOTE_FRESHNESS_SECONDS=120
ARB_QUOTE_BATCH_SIZE=50
ARB_ENABLE_SQLITE_HISTORY=true
ARB_SQLITE_PATH=arb_monitor.sqlite3
ARB_FINAL_REFRESH_TOP_N=5
ARB_MARKET_CSGO_RPS=4.5
ARB_ROUTE_MIN_PROFIT_BUFFER_PCT=0.0
```
