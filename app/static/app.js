const STORAGE_KEY = 'steam-arb-monitor-ui-v5';

const state = {
  markets: [],
  rows: [],
  meta: null,
  selectedRowKey: null,
  sortKey: 'hold_adjusted_profit',
  sortDirection: 'desc',
  density: 'compact',
  lens: 'profit',
};

function $(id) {
  return document.getElementById(id);
}

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function clamp(value, min = 0, max = 100) {
  const number = Number(value);
  if (Number.isNaN(number)) return min;
  return Math.min(Math.max(number, min), max);
}

function dash(value = 'n/a') {
  return value;
}

function formatMoney(value) {
  if (value === null || value === undefined) return dash();
  return new Intl.NumberFormat('ru-RU', {
    style: 'currency',
    currency: 'RUB',
    maximumFractionDigits: 2,
  }).format(Number(value));
}

function formatPercent(value) {
  if (value === null || value === undefined) return dash();
  return `${Number(value).toFixed(2)}%`;
}

function formatNumber(value, digits = 2) {
  if (value === null || value === undefined) return dash();
  return Number(value).toFixed(digits);
}

function formatAge(seconds) {
  if (seconds === null || seconds === undefined) return dash();
  const value = Number(seconds);
  if (value < 60) return `${value.toFixed(0)}s`;
  return `${(value / 60).toFixed(1)}m`;
}

function moneyClass(value) {
  const number = Number(value || 0);
  if (number > 0) return 'money-positive';
  if (number < 0) return 'money-negative';
  return '';
}

function rowKey(row) {
  return [row.name, row.buy_market, row.sell_market].map((part) => String(part ?? '')).join('::');
}

function sortRows(rows) {
  const key = state.sortKey;
  const dir = state.sortDirection === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const av = a[key];
    const bv = b[key];
    if (av === null || av === undefined) return 1;
    if (bv === null || bv === undefined) return -1;
    if (Array.isArray(av) && Array.isArray(bv)) {
      return av.join(',').localeCompare(bv.join(',')) * dir;
    }
    if (typeof av === 'number' && typeof bv === 'number') {
      return (av - bv) * dir;
    }
    return String(av).localeCompare(String(bv), 'ru') * dir;
  });
}

function getRecommendationLabel(value) {
  const labels = {
    candidate: 'candidate',
    watch: 'watch',
    skip: 'skip',
    needs_refresh: 'refresh',
    not_executable: 'no exec',
    missing_data: 'missing',
  };
  return labels[value] || value || 'unrated';
}

function getRecommendationClass(value) {
  if (value === 'candidate') return 'good';
  if (value === 'watch' || value === 'needs_refresh') return 'warn';
  if (value === 'skip' || value === 'not_executable' || value === 'missing_data') return 'bad';
  return '';
}

function riskClass(row) {
  const label = row.risk_label || 'unknown';
  return `risk-${label}`;
}

function lensSignal(row) {
  if (state.lens === 'risk') return clamp(row.risk_score ?? 0);
  if (state.lens === 'liquidity') return clamp(row.liquidity_score ?? 0);
  if (state.lens === 'freshness') {
    if (row.data_age_seconds === null || row.data_age_seconds === undefined) return 0;
    return clamp(100 - Number(row.data_age_seconds) / 3);
  }
  return clamp((row.profit_pct ?? 0) * 8);
}

function lensColorVar(row) {
  if (state.lens === 'risk') return 'var(--risk)';
  if (state.lens === 'liquidity') return 'var(--fresh)';
  if (state.lens === 'freshness') return 'var(--violet)';
  return Number(row.hold_adjusted_profit || 0) > 0 ? 'var(--profit)' : 'var(--risk)';
}

function flagBadges(flags) {
  if (!flags || !flags.length) return '<span class="muted">none</span>';
  return `<div class="flag-list">${flags.map((flag) => `<span class="flag">${escapeHtml(flag)}</span>`).join('')}</div>`;
}

function capabilityBadge(label, supported) {
  return `<span class="badge ${supported ? 'good' : 'bad'}">${label} ${supported ? 'yes' : 'no'}</span>`;
}

function renderMarketCards() {
  const root = $('marketCards');
  root.innerHTML = '';

  state.markets.forEach((market) => {
    const card = document.createElement('div');
    card.className = 'market-card';
    const availabilityClass = market.enabled ? 'good' : market.experimental ? 'bad' : 'warn';
    const availabilityLabel = market.enabled ? 'enabled' : market.experimental ? 'placeholder' : 'setup';
    card.innerHTML = `
      <div class="market-card-header">
        <strong>${escapeHtml(market.label)}</strong>
        <span class="badge ${availabilityClass}">${availabilityLabel}</span>
      </div>
      <p>${escapeHtml(market.note || 'Без заметки.')}</p>
      <div class="capability-row">
        ${capabilityBadge('discovery', market.supports_discovery)}
        ${capabilityBadge('full', market.supports_full_discovery)}
        ${capabilityBadge('history', market.supports_history)}
        ${capabilityBadge('14d', market.supports_sales_14d)}
        ${capabilityBadge('orderbook', market.supports_orderbook)}
        ${market.experimental ? '<span class="badge bad">experimental</span>' : ''}
      </div>
    `;
    root.appendChild(card);
  });
}

function createCheckbox(market, checked = false) {
  const label = document.createElement('label');
  label.className = `checkbox-item ${market.enabled ? '' : 'muted'}`;
  label.innerHTML = `
    <input type="checkbox" value="${escapeHtml(market.id)}" ${checked && market.enabled ? 'checked' : ''} ${market.enabled ? '' : 'disabled'}/>
    <span>${escapeHtml(market.label)}${market.enabled ? '' : market.experimental ? ' (placeholder)' : ' (setup)'}</span>
  `;
  return label;
}

function getEnabledMarketIds({ includeSteam = true } = {}) {
  return state.markets
    .filter((market) => market.enabled && (includeSteam || market.id !== 'steam'))
    .map((market) => market.id);
}

function getDefaultSelections() {
  return {
    buy: getEnabledMarketIds({ includeSteam: false }),
    sell: getEnabledMarketIds({ includeSteam: true }).filter((id) => id === 'steam'),
  };
}

function setCheckedMarkets(containerId, marketIds) {
  const wanted = new Set(marketIds);
  document.querySelectorAll(`#${containerId} input[type="checkbox"]`).forEach((input) => {
    input.checked = !input.disabled && wanted.has(input.value);
  });
}

function restoreSelections(saved) {
  const defaults = getDefaultSelections();
  setCheckedMarkets('buyMarkets', saved?.buy_markets?.length ? saved.buy_markets : defaults.buy);
  setCheckedMarkets('sellMarkets', saved?.sell_markets?.length ? saved.sell_markets : defaults.sell);
}

function renderSelectors() {
  const buyRoot = $('buyMarkets');
  const sellRoot = $('sellMarkets');
  buyRoot.innerHTML = '';
  sellRoot.innerHTML = '';

  state.markets.forEach((market) => {
    buyRoot.appendChild(createCheckbox(market, false));
    sellRoot.appendChild(createCheckbox(market, false));
  });

  restoreSelections(loadSettings());
  syncSteamSelection();
  bindMarketSelectionHandlers();
}

function renderWarnings(warnings) {
  const card = $('warningsCard');
  const list = $('warningsList');
  list.innerHTML = '';
  if (!warnings || warnings.length === 0) {
    card.classList.add('hidden');
    return;
  }
  warnings.forEach((warning) => {
    const li = document.createElement('li');
    li.textContent = warning;
    list.appendChild(li);
  });
  card.classList.remove('hidden');
}

function renderStats(rows, meta) {
  const root = $('stats');
  root.innerHTML = '';

  const candidate = rows.filter((row) => row.recommendation === 'candidate').length;
  const watch = rows.filter((row) => row.recommendation === 'watch' || row.recommendation === 'needs_refresh').length;
  const confirmed = rows.filter((row) => row.final_refresh_status === 'confirmed').length;
  const best = sortRows(rows)[0];
  const avgRisk = rows.length
    ? rows.reduce((acc, row) => acc + Number(row.risk_score || 0), 0) / rows.length
    : 0;
  const avgLiquidity = rows.length
    ? rows.reduce((acc, row) => acc + Number(row.liquidity_score || 0), 0) / rows.length
    : 0;

  const stats = [
    {
      label: 'Universe',
      value: meta?.discovered_items ?? 0,
      hint: `${meta?.evaluated_pairs ?? 0} evaluated pairs`,
      color: 'var(--fresh)',
    },
    {
      label: 'Rows',
      value: rows.length,
      hint: meta?.truncated ? 'output truncated' : 'current output',
      color: 'var(--accent)',
    },
    {
      label: 'Candidates',
      value: candidate,
      hint: `${watch} watch routes`,
      color: 'var(--profit)',
    },
    {
      label: 'Best hold P/L',
      value: best ? formatMoney(best.hold_adjusted_profit) : dash(),
      hint: best ? `${best.buy_market_label} → ${best.sell_market_label}` : 'no route selected',
      color: best && Number(best.hold_adjusted_profit || 0) > 0 ? 'var(--profit)' : 'var(--risk)',
    },
    {
      label: 'Avg risk',
      value: avgRisk.toFixed(0),
      hint: `${confirmed} confirmed refresh`,
      color: avgRisk < 35 ? 'var(--profit)' : avgRisk < 60 ? 'var(--warn)' : 'var(--risk)',
    },
    {
      label: 'Liquidity',
      value: `${avgLiquidity.toFixed(0)}%`,
      hint: 'average executable depth',
      color: 'var(--violet)',
    },
  ];

  stats.forEach((stat) => {
    const el = document.createElement('div');
    el.className = 'stat';
    el.style.setProperty('--stat-color', stat.color);
    el.innerHTML = `
      <div class="label">${escapeHtml(stat.label)}</div>
      <div class="value">${escapeHtml(stat.value)}</div>
      <div class="hint">${escapeHtml(stat.hint)}</div>
    `;
    root.appendChild(el);
  });
}

function renderEmptyTable() {
  const body = $('resultBody');
  body.innerHTML = `
    <tr>
      <td colspan="14">
        <div class="empty-inspector">
          <strong>Нет результатов</strong>
          <span class="muted">Настрой маршрут и запусти scan.</span>
        </div>
      </td>
    </tr>
  `;
  $('exportCsvButton').disabled = true;
  renderInspector(null);
}

function renderTable(rows) {
  const body = $('resultBody');
  body.innerHTML = '';
  const sorted = sortRows(rows);

  if (!sorted.length) {
    renderEmptyTable();
    updateSortIndicators();
    return;
  }

  if (!state.selectedRowKey || !sorted.some((row) => rowKey(row) === state.selectedRowKey)) {
    state.selectedRowKey = rowKey(sorted[0]);
  }

  sorted.forEach((row) => {
    const tr = document.createElement('tr');
    const key = rowKey(row);
    const recommendation = row.recommendation ? `table-row-${row.recommendation}` : '';
    tr.className = `${recommendation} ${key === state.selectedRowKey ? 'is-selected' : ''}`;
    tr.dataset.rowKey = key;
    tr.style.setProperty('--row-signal', lensColorVar(row));

    const riskLabel = row.risk_label || 'unknown';
    const signal = lensSignal(row);
    const meterColor = lensColorVar(row);
    const refreshStatus = row.final_refresh_status || 'not_requested';

    tr.innerHTML = `
      <td class="item-cell">
        <div class="item-name">${escapeHtml(row.name)}</div>
        <div class="row-subtext">
          <span class="badge ${getRecommendationClass(row.recommendation)}">${escapeHtml(getRecommendationLabel(row.recommendation))}</span>
        </div>
      </td>
      <td class="route-cell">
        <div class="route-line">
          <span class="route-market">${escapeHtml(row.buy_market_label || dash())}</span>
          <span class="route-arrow">→</span>
          <span class="route-market">${escapeHtml(row.sell_market_label || dash())}</span>
        </div>
        <div class="row-subtext">${escapeHtml(formatMoney(row.buy_price))} → ${escapeHtml(formatMoney(row.sell_price))}</div>
      </td>
      <td class="number-cell">${escapeHtml(formatMoney(row.net_buy))}</td>
      <td class="number-cell">${escapeHtml(formatMoney(row.net_sell_now))}</td>
      <td class="number-cell lens-profit ${moneyClass(row.hold_adjusted_profit)}" style="--lens-color: var(--profit)">
        <strong>${escapeHtml(formatMoney(row.hold_adjusted_profit))}</strong>
      </td>
      <td class="number-cell lens-profit ${moneyClass(row.profit_pct)}" style="--lens-color: var(--profit)">${escapeHtml(formatPercent(row.profit_pct))}</td>
      <td class="number-cell">${escapeHtml(formatPercent(row.diff_pct))}</td>
      <td class="number-cell">${escapeHtml(formatNumber(row.executable_qty, 4))}</td>
      <td class="lens-liquidity" style="--lens-color: var(--fresh)">
        <div class="signal-meter" style="--meter-color: var(--fresh); --signal: ${clamp(row.liquidity_score ?? 0)}">
          <span></span>
        </div>
        <div class="row-subtext">${escapeHtml(formatNumber(row.liquidity_score, 0))}%</div>
      </td>
      <td class="lens-risk" style="--lens-color: var(--risk)">
        <span class="risk-pill ${riskClass(row)}">${escapeHtml(row.risk_score ?? dash())}</span>
        <div class="row-subtext">${escapeHtml(riskLabel)}</div>
      </td>
      <td class="number-cell lens-freshness" style="--lens-color: var(--violet)">${escapeHtml(formatAge(row.data_age_seconds))}</td>
      <td><span class="refresh-status ${escapeHtml(refreshStatus)}">${escapeHtml(refreshStatus)}</span></td>
      <td class="number-cell" data-column="forensic">
        <span class="row-subtext">buy</span> ${escapeHtml(formatMoney(row.buy_fee))}<br/>
        <span class="row-subtext">sell</span> ${escapeHtml(formatMoney(row.sell_fee))}
      </td>
      <td data-column="forensic">${flagBadges(row.flags)}</td>
    `;

    tr.addEventListener('click', () => {
      state.selectedRowKey = key;
      renderTable(state.rows);
    });

    body.appendChild(tr);
  });

  const selected = sorted.find((row) => rowKey(row) === state.selectedRowKey) || sorted[0];
  renderInspector(selected);
  $('exportCsvButton').disabled = rows.length === 0;
  updateSortIndicators();
}

function renderInspector(row) {
  const root = $('inspectorContent');
  if (!row) {
    root.innerHTML = `
      <div class="empty-inspector">
        <span class="muted">Выбери строку после скана.</span>
        <div class="empty-grid" aria-hidden="true"><span></span><span></span><span></span></div>
      </div>
    `;
    return;
  }

  const components = row.risk_components || {};
  const componentRows = [
    ['Price', components.price_risk ?? 0, 'var(--risk)'],
    ['Liquidity', components.liquidity_risk ?? 0, 'var(--fresh)'],
    ['Freshness', components.freshness_risk ?? 0, 'var(--violet)'],
    ['Route', components.route_risk ?? 0, 'var(--warn)'],
  ];

  root.innerHTML = `
    <h3 class="inspector-title">${escapeHtml(row.name)}</h3>
    <div class="inspector-route">
      <div class="route-node">
        <span>Buy</span>
        <strong>${escapeHtml(row.buy_market_label || dash())}</strong>
      </div>
      <div class="route-connector">→</div>
      <div class="route-node">
        <span>Sell</span>
        <strong>${escapeHtml(row.sell_market_label || dash())}</strong>
      </div>
    </div>

    <div class="metric-grid">
      <div class="metric">
        <span>Hold P/L</span>
        <strong class="${moneyClass(row.hold_adjusted_profit)}">${escapeHtml(formatMoney(row.hold_adjusted_profit))}</strong>
      </div>
      <div class="metric">
        <span>Now P/L</span>
        <strong class="${moneyClass(row.net_profit_now)}">${escapeHtml(formatMoney(row.net_profit_now))}</strong>
      </div>
      <div class="metric">
        <span>Net buy</span>
        <strong>${escapeHtml(formatMoney(row.net_buy))}</strong>
      </div>
      <div class="metric">
        <span>Net sell</span>
        <strong>${escapeHtml(formatMoney(row.net_sell_now))}</strong>
      </div>
      <div class="metric">
        <span>Executable</span>
        <strong>${escapeHtml(formatNumber(row.executable_qty, 4))}</strong>
      </div>
      <div class="metric">
        <span>Liquidity</span>
        <strong>${escapeHtml(formatNumber(row.liquidity_score, 0))}%</strong>
      </div>
    </div>

    <div class="risk-components">
      ${componentRows
        .map(
          ([label, value, color]) => `
            <div class="component-row">
              <span>${escapeHtml(label)}</span>
              <div class="component-bar" style="--component-color: ${color}">
                <span style="--component: ${clamp(value)}"></span>
              </div>
              <strong>${escapeHtml(value)}</strong>
            </div>
          `,
        )
        .join('')}
    </div>

    <div class="metric-grid">
      <div class="metric">
        <span>Risk</span>
        <strong class="${riskClass(row)}">${escapeHtml(row.risk_score ?? dash())} ${escapeHtml(row.risk_label || '')}</strong>
      </div>
      <div class="metric">
        <span>Age</span>
        <strong>${escapeHtml(formatAge(row.data_age_seconds))}</strong>
      </div>
      <div class="metric">
        <span>Buy sales 14d</span>
        <strong>${escapeHtml(row.buy_sales_14d ?? dash())}</strong>
      </div>
      <div class="metric">
        <span>Sell sales 14d</span>
        <strong>${escapeHtml(row.sell_sales_14d ?? dash())}</strong>
      </div>
    </div>

    ${flagBadges(row.flags)}
  `;
}

function getCheckedMarkets(containerId) {
  return [...document.querySelectorAll(`#${containerId} input:checked`)].map((input) => input.value);
}

function validateSelections() {
  const buyMarkets = getCheckedMarkets('buyMarkets');
  const sellMarkets = getCheckedMarkets('sellMarkets');
  const minDealPrice = Number($('minDealPrice').value || 0);
  const maxDealPrice = Number($('maxDealPrice').value || 0);

  if (!buyMarkets.length) {
    return 'Выбери хотя бы одну площадку в Buy markets.';
  }
  if (!sellMarkets.length) {
    return 'Выбери хотя бы одну площадку в Sell markets.';
  }
  if (buyMarkets.includes('steam') && sellMarkets.includes('steam')) {
    return 'Steam нельзя одновременно выбрать и в Buy markets, и в Sell markets.';
  }
  if ($('minDealPrice').value && $('maxDealPrice').value && minDealPrice > maxDealPrice) {
    return 'Минимальная цена входа не может быть больше максимальной.';
  }
  return null;
}

function buildPayload() {
  const explicitItems = $('explicitItems').value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
  return {
    buy_markets: getCheckedMarkets('buyMarkets'),
    sell_markets: getCheckedMarkets('sellMarkets'),
    query: $('query').value.trim(),
    explicit_items: explicitItems,
    limit: Number($('limit').value || 0),
    max_results: Number($('maxResults').value || 0),
    target_quantity: Number($('targetQuantity').value || 1),
    profitable_only: $('profitableOnly').checked,
    min_spread_pct: Number($('minSpread').value || 0),
    max_risk_score: Number($('maxRisk').value || 100),
    min_deal_price: $('minDealPrice').value ? Number($('minDealPrice').value) : null,
    max_deal_price: $('maxDealPrice').value ? Number($('maxDealPrice').value) : null,
    show_best_pair_only: $('bestPairOnly').checked,
    include_buy_fees: $('includeBuyFees').checked,
    include_sell_fees: $('includeSellFees').checked,
    scan_scope: $('scanScope').value,
    final_refresh: $('finalRefresh').checked,
    refresh_top_n: Number($('refreshTopN').value || 0),
    include_anchor_steam: true,
  };
}

function syncSteamSelection(changedGroup = null) {
  const buySteam = document.querySelector('#buyMarkets input[value="steam"]');
  const sellSteam = document.querySelector('#sellMarkets input[value="steam"]');
  if (!buySteam || !sellSteam) return;

  if (changedGroup === 'buy' && buySteam.checked) {
    sellSteam.checked = false;
  } else if (changedGroup === 'sell' && sellSteam.checked) {
    buySteam.checked = false;
  } else if (buySteam.checked && sellSteam.checked) {
    sellSteam.checked = false;
  }
}

function bindMarketSelectionHandlers() {
  document.querySelectorAll('#buyMarkets input').forEach((input) => {
    input.addEventListener('change', () => {
      syncSteamSelection('buy');
      persistSettings();
    });
  });
  document.querySelectorAll('#sellMarkets input').forEach((input) => {
    input.addEventListener('change', () => {
      syncSteamSelection('sell');
      persistSettings();
    });
  });
}

function setScenarioPreset(mode) {
  const enabledNonSteam = getEnabledMarketIds({ includeSteam: false });
  if (mode === 'buy_all_sell_steam') {
    setCheckedMarkets('buyMarkets', enabledNonSteam);
    setCheckedMarkets('sellMarkets', ['steam']);
  } else if (mode === 'buy_steam_sell_all') {
    setCheckedMarkets('buyMarkets', ['steam']);
    setCheckedMarkets('sellMarkets', enabledNonSteam);
  }
  syncSteamSelection();
  persistSettings();
}

function applyGroupAction(group, action) {
  if (group === 'buy') {
    if (action === 'enabled') setCheckedMarkets('buyMarkets', getEnabledMarketIds({ includeSteam: true }));
    if (action === 'nonsteam') setCheckedMarkets('buyMarkets', getEnabledMarketIds({ includeSteam: false }));
    if (action === 'clear') setCheckedMarkets('buyMarkets', []);
  }
  if (group === 'sell') {
    if (action === 'enabled') setCheckedMarkets('sellMarkets', getEnabledMarketIds({ includeSteam: true }));
    if (action === 'steam') setCheckedMarkets('sellMarkets', ['steam']);
    if (action === 'clear') setCheckedMarkets('sellMarkets', []);
  }
  syncSteamSelection(group);
  persistSettings();
}

function loadSettings() {
  try {
    return JSON.parse(window.localStorage.getItem(STORAGE_KEY) || 'null');
  } catch (error) {
    console.warn('Failed to load saved UI state', error);
    return null;
  }
}

function persistSettings() {
  const data = {
    buy_markets: getCheckedMarkets('buyMarkets'),
    sell_markets: getCheckedMarkets('sellMarkets'),
    query: $('query').value,
    explicit_items: $('explicitItems').value,
    limit: $('limit').value,
    max_results: $('maxResults').value,
    target_quantity: $('targetQuantity').value,
    refresh_top_n: $('refreshTopN').value,
    min_spread_pct: $('minSpread').value,
    max_risk_score: $('maxRisk').value,
    min_deal_price: $('minDealPrice').value,
    max_deal_price: $('maxDealPrice').value,
    profitable_only: $('profitableOnly').checked,
    best_pair_only: $('bestPairOnly').checked,
    include_buy_fees: $('includeBuyFees').checked,
    include_sell_fees: $('includeSellFees').checked,
    final_refresh: $('finalRefresh').checked,
    scan_scope: $('scanScope').value,
    density: state.density,
    lens: state.lens,
  };
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
}

function restoreControls() {
  const saved = loadSettings();
  if (!saved) return;
  if (saved.query !== undefined) $('query').value = saved.query;
  if (saved.explicit_items !== undefined) $('explicitItems').value = saved.explicit_items;
  if (saved.limit !== undefined) $('limit').value = saved.limit;
  if (saved.max_results !== undefined) $('maxResults').value = saved.max_results;
  if (saved.target_quantity !== undefined) $('targetQuantity').value = saved.target_quantity;
  if (saved.refresh_top_n !== undefined) $('refreshTopN').value = saved.refresh_top_n;
  if (saved.min_spread_pct !== undefined) $('minSpread').value = saved.min_spread_pct;
  if (saved.max_risk_score !== undefined) $('maxRisk').value = saved.max_risk_score;
  if (saved.min_deal_price !== undefined) $('minDealPrice').value = saved.min_deal_price;
  if (saved.max_deal_price !== undefined) $('maxDealPrice').value = saved.max_deal_price;
  if (saved.profitable_only !== undefined) $('profitableOnly').checked = saved.profitable_only;
  if (saved.best_pair_only !== undefined) $('bestPairOnly').checked = saved.best_pair_only;
  if (saved.include_buy_fees !== undefined) $('includeBuyFees').checked = saved.include_buy_fees;
  if (saved.include_sell_fees !== undefined) $('includeSellFees').checked = saved.include_sell_fees;
  if (saved.final_refresh !== undefined) $('finalRefresh').checked = saved.final_refresh;
  if (saved.scan_scope !== undefined) $('scanScope').value = saved.scan_scope;
  if (saved.density !== undefined) state.density = saved.density;
  if (saved.lens !== undefined) state.lens = saved.lens;
}

function registerControlPersistence() {
  [
    'query',
    'explicitItems',
    'limit',
    'maxResults',
    'targetQuantity',
    'refreshTopN',
    'minSpread',
    'maxRisk',
    'minDealPrice',
    'maxDealPrice',
    'profitableOnly',
    'bestPairOnly',
    'includeBuyFees',
    'includeSellFees',
    'finalRefresh',
    'scanScope',
  ].forEach((id) => {
    $(id).addEventListener('change', persistSettings);
    $(id).addEventListener('input', persistSettings);
  });
}

function rowsToCsv(rows) {
  const columns = [
    ['Предмет', 'name'],
    ['Купить на', 'buy_market_label'],
    ['Цена покупки', 'buy_price'],
    ['Buy fee', 'buy_fee'],
    ['Net buy', 'net_buy'],
    ['Продать на', 'sell_market_label'],
    ['Цена продажи', 'sell_price'],
    ['Sell fee', 'sell_fee'],
    ['Net sell', 'net_sell_now'],
    ['Спред %', 'diff_pct'],
    ['Net profit', 'net_profit_now'],
    ['Executable qty', 'executable_qty'],
    ['Liquidity score', 'liquidity_score'],
    ['Hold profit', 'hold_adjusted_profit'],
    ['Profit %', 'profit_pct'],
    ['Data age sec', 'data_age_seconds'],
    ['Final refresh', 'final_refresh_status'],
    ['Buy sales 14d', 'buy_sales_14d'],
    ['Sell sales 14d', 'sell_sales_14d'],
    ['Risk score', 'risk_score'],
    ['Risk label', 'risk_label'],
    ['Flags', 'flags'],
    ['Recommendation', 'recommendation'],
  ];
  const escapeValue = (value) => {
    const normalized = Array.isArray(value) ? value.join('|') : value ?? '';
    return `"${String(normalized).replaceAll('"', '""')}"`;
  };
  return [
    columns.map(([title]) => escapeValue(title)).join(','),
    ...rows.map((row) => columns.map(([, key]) => escapeValue(row[key])).join(',')),
  ].join('\n');
}

function exportCsv() {
  if (!state.rows.length) return;
  const blob = new Blob([rowsToCsv(sortRows(state.rows))], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `steam_arb_scan_${new Date().toISOString().replace(/[:.]/g, '-')}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

async function fetchMarkets() {
  try {
    const response = await fetch('/api/markets');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.markets = await response.json();
    renderMarketCards();
    renderSelectors();
  } catch (error) {
    $('status').textContent = `Ошибка загрузки маркетов: ${error.message}`;
    console.error(error);
  }
}

async function scan() {
  const validationError = validateSelections();
  if (validationError) {
    state.rows = [];
    state.meta = null;
    state.selectedRowKey = null;
    renderWarnings([validationError]);
    renderStats([], null);
    renderTable([]);
    $('status').textContent = validationError;
    return;
  }

  $('scanButton').disabled = true;
  document.body.classList.add('is-scanning');
  $('status').textContent = 'Сканирую...';
  try {
    const response = await fetch('/api/scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(buildPayload()),
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const data = await response.json();
    state.rows = data.results || [];
    state.meta = data;
    state.selectedRowKey = state.rows.length ? rowKey(sortRows(state.rows)[0]) : null;
    renderWarnings(data.warnings || []);
    renderStats(state.rows, data);
    renderTable(state.rows);
    $('status').textContent = `Готово. Universe: ${data.discovered_items ?? 0}, пар: ${data.evaluated_pairs ?? 0}, строк: ${state.rows.length}. Seed: ${data.seed_market}.`;
  } catch (error) {
    state.rows = [];
    state.meta = null;
    state.selectedRowKey = null;
    renderWarnings([`Ошибка сканирования: ${error.message}`]);
    renderStats([], null);
    renderTable([]);
    $('status').textContent = `Ошибка сканирования: ${error.message}`;
    console.error(error);
  } finally {
    $('scanButton').disabled = false;
    document.body.classList.remove('is-scanning');
  }
}

function updateSortIndicators() {
  document.querySelectorAll('#resultTable th').forEach((th) => {
    const isActive = th.dataset.key === state.sortKey;
    th.classList.toggle('is-sorted', isActive);
    th.setAttribute('aria-sort', isActive ? (state.sortDirection === 'asc' ? 'ascending' : 'descending') : 'none');
  });
}

function registerSorting() {
  document.querySelectorAll('#resultTable th').forEach((th) => {
    th.addEventListener('click', () => {
      const key = th.dataset.key;
      if (!key) return;
      if (state.sortKey === key) {
        state.sortDirection = state.sortDirection === 'asc' ? 'desc' : 'asc';
      } else {
        state.sortKey = key;
        state.sortDirection = 'desc';
      }
      renderTable(state.rows);
    });
  });
}

function registerPresetButtons() {
  $('presetBuyAllSellSteam').addEventListener('click', () => setScenarioPreset('buy_all_sell_steam'));
  $('presetBuySteamSellAll').addEventListener('click', () => setScenarioPreset('buy_steam_sell_all'));
  document.querySelectorAll('.mini-actions .chip').forEach((button) => {
    button.addEventListener('click', () => applyGroupAction(button.dataset.group, button.dataset.action));
  });
}

function applyModeButtons() {
  document.body.dataset.density = state.density;
  document.body.dataset.lens = state.lens;

  document.querySelectorAll('.segment[data-density]').forEach((button) => {
    button.classList.toggle('is-active', button.dataset.density === state.density);
  });
  document.querySelectorAll('.segment[data-lens]').forEach((button) => {
    button.classList.toggle('is-active', button.dataset.lens === state.lens);
  });
}

function registerModeButtons() {
  document.querySelectorAll('.segment[data-density]').forEach((button) => {
    button.addEventListener('click', () => {
      state.density = button.dataset.density;
      applyModeButtons();
      persistSettings();
    });
  });

  document.querySelectorAll('.segment[data-lens]').forEach((button) => {
    button.addEventListener('click', () => {
      state.lens = button.dataset.lens;
      applyModeButtons();
      renderTable(state.rows);
      persistSettings();
    });
  });
}

window.addEventListener('DOMContentLoaded', async () => {
  restoreControls();
  applyModeButtons();
  renderStats([], null);
  renderTable([]);
  await fetchMarkets();
  registerSorting();
  registerControlPersistence();
  registerPresetButtons();
  registerModeButtons();
  $('scanButton').addEventListener('click', scan);
  $('exportCsvButton').addEventListener('click', exportCsv);
});
