# Что улучшено

- Добавлен режим **Full seed scan** для анализа всего universe seed-market.
- Добавлены фильтры **Мин./Макс. цена входа**.
- Добавлен отдельный лимит **Макс. строк в выдаче**.
- Добавлены быстрые пресеты сценариев:
  - покупка на маркетах → продажа в Steam;
  - покупка в Steam → продажа на маркетах.
- Добавлены быстрые действия у блоков Buy/Sell: enabled / non-Steam / steam / clear.
- Улучшена таблица: теперь показываются `Net buy` и `Net sell`.
- Добавлены карточки статистики по universe и числу оценённых пар.
- Добавлен **экспорт CSV**.
- Состояние интерфейса сохраняется в `localStorage`.
- Обновлены версии статики (`?v=3`), чтобы браузер не тянул старый JS/CSS.

## Что добавлено в следующем инкременте

- Добавлен per-market rate limiting: Steam, WAXPEER, market.csgo.com и CS.MONEY имеют отдельные RPS-настройки.
- Добавлен batch lookup: WAXPEER использует `mass-info` списком имён, market.csgo.com батчит `get-list-items-info` и ограничивает точечные price lookup.
- Добавлен SQLite history/cache для котировок, запусков скана и найденных opportunities.
- Добавлена route-aware модель комиссий: отдельно `buy_fee`, `sell_fee`, fixed fees и минимальный profit buffer.
- Добавлен orderbook-aware расчёт: `target_quantity`, VWAP покупки/продажи, executable quantity, liquidity score и slippage.
- Добавлен Risk V2: компоненты `price_risk`, `liquidity_risk`, `freshness_risk`, `route_risk`, stale flags и partial orderbook flags.
- Добавлен финальный refresh top-N строк перед выдачей, чтобы лучшие кандидаты подтверждались свежим запросом.
- Обновлён UI и CSV: теперь показываются executable quantity, liquidity score, age seconds и статус final refresh.
