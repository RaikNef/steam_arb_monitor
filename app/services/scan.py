from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

from app.adapters.errors import PartialDiscoveryError
from app.adapters.registry import AdapterRegistry
from app.config import Settings
from app.models import MarketQuote
from app.schemas import ScanRequest, ScanResponse
from app.services.fx import FxService
from app.services.normalize import is_probably_exact_item_name, normalize_item_name
from app.services.risk import evaluate_directed_pair
from app.services.store import ScanStore


class ScanService:
    def __init__(self, registry: AdapterRegistry, settings: Settings) -> None:
        self.registry = registry
        self.settings = settings
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_requests)
        self.fx = FxService(settings)
        self.store = ScanStore(settings.sqlite_path) if settings.enable_sqlite_history else None

    def close(self) -> None:
        if self.store is not None:
            self.store.close()

    async def scan(self, request: ScanRequest) -> ScanResponse:
        warnings = self._validate_request(request)
        seed_market_id = self._resolve_seed_market(request)
        if self._has_fatal_warning(warnings):
            return ScanResponse(
                mode="directed_pairs",
                seed_market=seed_market_id,
                total_items=0,
                discovered_items=0,
                evaluated_pairs=0,
                returned_rows=0,
                truncated=False,
                scan_scope=request.scan_scope,
                results=[],
                warnings=warnings,
            )

        selected_market_ids = self._selected_markets(request)
        item_names, item_warnings = await self._resolve_item_names(request, seed_market_id)
        warnings.extend(item_warnings)
        if not item_names:
            return ScanResponse(
                mode="directed_pairs",
                seed_market=seed_market_id,
                total_items=0,
                discovered_items=0,
                evaluated_pairs=0,
                returned_rows=0,
                truncated=False,
                scan_scope=request.scan_scope,
                results=[],
                warnings=warnings + ["Не удалось получить список предметов для сканирования."],
            )

        include_anchor_steam = request.include_anchor_steam and "steam" not in selected_market_ids
        quote_matrix = await self._fetch_quotes(item_names, selected_market_ids, include_anchor_steam)
        quote_matrix = await self._convert_matrix_to_rub(quote_matrix)

        rows = self._build_rows(request, item_names, quote_matrix)
        filtered_rows = self._filter_rows(request, rows)

        if request.show_best_pair_only:
            filtered_rows = self._best_rows_per_item(filtered_rows)

        filtered_rows.sort(
            key=lambda row: (
                row.get("hold_adjusted_profit") if row.get("hold_adjusted_profit") is not None else -10**9,
                row.get("net_profit_now") if row.get("net_profit_now") is not None else -10**9,
                row.get("diff_pct") if row.get("diff_pct") is not None else -10**9,
            ),
            reverse=True,
        )

        if request.final_refresh:
            filtered_rows = await self._refresh_top_rows(request, filtered_rows)
            filtered_rows = self._filter_rows(request, filtered_rows)
            filtered_rows.sort(
                key=lambda row: (
                    row.get("hold_adjusted_profit") if row.get("hold_adjusted_profit") is not None else -10**9,
                    row.get("net_profit_now") if row.get("net_profit_now") is not None else -10**9,
                    row.get("diff_pct") if row.get("diff_pct") is not None else -10**9,
                ),
                reverse=True,
            )

        truncated = False
        if request.max_results > 0 and len(filtered_rows) > request.max_results:
            truncated = True
            warnings.append(
                f"Выдача обрезана до {request.max_results} строк для удобства интерфейса."
            )
            filtered_rows = filtered_rows[: request.max_results]

        if request.scan_scope == "all_seed" and request.limit == 0:
            warnings.append(
                "Полный seed-scan без лимита может выполняться долго: при необходимости задай лимит предметов."
            )

        if seed_market_id != "steam" and "steam" in selected_market_ids:
            warnings.append(
                f"Для discovery использован fallback seed market: {seed_market_id}. "
                "Steam выбран в паре, но не использован как seed market."
            )

        if not filtered_rows:
            warnings.append("После применения фильтров не осталось ни одной пары.")

        if self.store is not None:
            self.store.record_scan(
                scan_scope=request.scan_scope,
                seed_market=seed_market_id,
                discovered_items=len(item_names),
                evaluated_pairs=len(rows),
                returned_rows=len(filtered_rows),
                warnings=warnings,
                rows=filtered_rows,
            )

        return ScanResponse(
            mode="directed_pairs",
            seed_market=seed_market_id,
            total_items=len(filtered_rows),
            discovered_items=len(item_names),
            evaluated_pairs=len(rows),
            returned_rows=len(filtered_rows),
            truncated=truncated,
            scan_scope=request.scan_scope,
            results=filtered_rows,
            warnings=warnings,
        )

    def _validate_request(self, request: ScanRequest) -> list[str]:
        warnings: list[str] = []
        buy_markets = self._dedupe_markets(request.buy_markets)
        sell_markets = self._dedupe_markets(request.sell_markets)

        if not buy_markets:
            warnings.append("Выбери хотя бы одну площадку в блоке Buy markets.")
        if not sell_markets:
            warnings.append("Выбери хотя бы одну площадку в блоке Sell markets.")

        if "steam" in buy_markets and "steam" in sell_markets:
            warnings.append("Steam нельзя одновременно выбрать и в Buy markets, и в Sell markets.")

        overlap = sorted(set(buy_markets) & set(sell_markets))
        overlap_non_steam = [market for market in overlap if market != "steam"]
        if overlap_non_steam:
            warnings.append(
                "Одинаковые площадки в Buy и Sell будут пропущены: "
                + ", ".join(overlap_non_steam)
                + "."
            )

        if (
            request.min_deal_price is not None
            and request.max_deal_price is not None
            and request.min_deal_price > request.max_deal_price
        ):
            warnings.append("Минимальная цена входа не может быть больше максимальной.")

        return warnings

    def _has_fatal_warning(self, warnings: list[str]) -> bool:
        fatal_prefixes = (
            "Выбери хотя бы одну площадку",
            "Steam нельзя одновременно",
            "Минимальная цена входа не может быть больше",
        )
        return any(warning.startswith(fatal_prefixes) for warning in warnings)

    def _dedupe_markets(self, market_ids: list[str]) -> list[str]:
        unique: list[str] = []
        for market_id in market_ids:
            if market_id and market_id not in unique:
                unique.append(market_id)
        return unique

    def _selected_markets(self, request: ScanRequest) -> list[str]:
        return self._dedupe_markets([*request.buy_markets, *request.sell_markets])

    def _resolve_seed_market(self, request: ScanRequest) -> str:
        selected_market_ids = self._selected_markets(request)
        requested = request.seed_market
        if requested:
            adapter = self.registry.get(requested)
            if adapter.capabilities.supports_discovery:
                return requested

        if "steam" in selected_market_ids:
            steam_adapter = self.registry.get("steam")
            if steam_adapter.capabilities.supports_discovery:
                return "steam"

        for market_id in selected_market_ids:
            adapter = self.registry.get(market_id)
            if adapter.capabilities.supports_discovery:
                return market_id

        fallback = self.registry.get(self.settings.seed_fallback_market)
        if fallback.capabilities.supports_discovery:
            return self.settings.seed_fallback_market
        return "steam"

    async def _resolve_item_names(self, request: ScanRequest, seed_market_id: str) -> tuple[list[str], list[str]]:
        warnings: list[str] = []
        normalized_explicit = [normalize_item_name(item) for item in request.explicit_items if normalize_item_name(item)]
        if normalized_explicit and request.scan_scope != "all_seed":
            items = list(dict.fromkeys(normalized_explicit))
            if request.limit > 0:
                items = items[: request.limit]
            return items, warnings
        if normalized_explicit and request.scan_scope == "all_seed":
            warnings.append("Явный список предметов проигнорирован: в режиме full seed scan universe берётся из seed market.")

        adapter = self.registry.get(seed_market_id)
        limit = None if request.limit == 0 else request.limit

        if request.scan_scope == "all_seed":
            if not getattr(adapter.capabilities, "supports_full_discovery", False):
                warnings.append(
                    f"Площадка {adapter.label} не поддерживает полный universe-scan. Использую обычный query discovery."
                )
            else:
                try:
                    names = await adapter.search_all_items(limit)
                except PartialDiscoveryError as exc:
                    warnings.append(str(exc))
                    names = exc.items
                except Exception as exc:
                    warnings.append(f"Полный seed-scan не удался: {exc}")
                    names = []
                deduped = list(dict.fromkeys(normalize_item_name(name) for name in names if normalize_item_name(name)))
                if limit is not None and len(deduped) < limit:
                    warnings.append(
                        f"Seed market вернул {len(deduped)} предметов при запрошенном лимите {limit}. "
                        "Это может быть ограничение/ответ Steam discovery, а не лимит таблицы выдачи."
                    )
                return deduped if limit is None else deduped[:limit], warnings

        normalized_query = normalize_item_name(request.query)
        if is_probably_exact_item_name(normalized_query):
            return [normalized_query], warnings

        effective_limit = limit or 200
        try:
            names = await adapter.search_items(normalized_query, effective_limit)
        except Exception as exc:
            warnings.append(f"Discovery query завершился ошибкой: {exc}")
            names = []
        deduped = list(dict.fromkeys(normalize_item_name(name) for name in names if normalize_item_name(name)))
        return deduped[:effective_limit], warnings

    async def _fetch_quotes(
        self,
        item_names: list[str],
        selected_market_ids: list[str],
        include_anchor_steam: bool,
        *,
        force_refresh: bool = False,
    ) -> dict[str, dict[str, MarketQuote]]:
        market_ids = list(dict.fromkeys(selected_market_ids + (["steam"] if include_anchor_steam else [])))
        matrix: dict[str, dict[str, MarketQuote]] = {name: {} for name in item_names}
        tasks = [
            self._fetch_market_quotes(item_names, market_id, matrix, force_refresh=force_refresh)
            for market_id in market_ids
        ]
        await asyncio.gather(*tasks)
        return matrix

    async def _fetch_market_quotes(
        self,
        item_names: list[str],
        market_id: str,
        matrix: dict[str, dict[str, MarketQuote]],
        *,
        force_refresh: bool,
    ) -> None:
        adapter = self.registry.get(market_id)
        batch_size = max(int(getattr(adapter, "quote_batch_size", 1) or 1), 1)
        tasks = [
            self._fetch_market_batch(
                item_names[start : start + batch_size],
                market_id,
                matrix,
                force_refresh=force_refresh,
            )
            for start in range(0, len(item_names), batch_size)
        ]
        await asyncio.gather(*tasks)

    async def _fetch_market_batch(
        self,
        item_names: list[str],
        market_id: str,
        matrix: dict[str, dict[str, MarketQuote]],
        *,
        force_refresh: bool,
    ) -> None:
        adapter = self.registry.get(market_id)
        missing: list[str] = []

        for item_name in item_names:
            cached = None
            if self.store is not None and not force_refresh:
                cached = self.store.get_quote(market_id, item_name, self.settings.quote_freshness_seconds)
            if cached is None:
                missing.append(item_name)
            else:
                matrix[item_name][market_id] = cached

        if not missing:
            return

        async with self._semaphore:
            try:
                if hasattr(adapter, "get_quotes"):
                    quotes = await adapter.get_quotes(missing)
                else:
                    quotes = {item_name: await adapter.get_quote(item_name) for item_name in missing}
            except Exception as exc:
                if self.store is not None:
                    for item_name in missing:
                        self.store.record_api_error(market_id, item_name, str(exc))
                quotes = {
                    item_name: adapter.unavailable_quote(item_name, f"{adapter.label} batch lookup failed: {exc}")
                    for item_name in missing
                }

        for item_name in missing:
            quote = quotes.get(item_name) or quotes.get(normalize_item_name(item_name))
            if quote is None:
                quote = adapter.unavailable_quote(item_name, f"{adapter.label} returned no quote for this item.")
            matrix[item_name][market_id] = quote

    async def _convert_matrix_to_rub(
        self,
        quote_matrix: dict[str, dict[str, MarketQuote]],
    ) -> dict[str, dict[str, MarketQuote]]:
        converted: dict[str, dict[str, MarketQuote]] = {}

        for item_name, quotes_by_market in quote_matrix.items():
            converted[item_name] = {}

            for market_id, quote in quotes_by_market.items():
                try:
                    converted_quote = await self.fx.convert_quote_to_rub(quote)
                except Exception as exc:
                    converted_quote = MarketQuote(
                        market=quote.market,
                        label=quote.label,
                        name=quote.name,
                        normalized_name=quote.normalized_name,
                        price=None,
                        currency="RUB",
                        sell_orders=quote.sell_orders,
                        sales_14d=quote.sales_14d,
                        history=[],
                        hold_days=quote.hold_days,
                        fee_pct=quote.fee_pct,
                        unavailable_reason=f"FX conversion failed: {exc}",
                        extra=dict(quote.extra),
                    )
                converted[item_name][market_id] = converted_quote
                if self.store is not None:
                    self.store.record_quote(converted_quote)

        return converted

    def _build_rows(
        self,
        request: ScanRequest,
        item_names: list[str],
        quote_matrix: dict[str, dict[str, MarketQuote]],
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        buy_markets = self._dedupe_markets(request.buy_markets)
        sell_markets = self._dedupe_markets(request.sell_markets)

        for item_name in item_names:
            quotes_by_market = quote_matrix.get(item_name, {})
            anchor = quotes_by_market.get("steam") if request.include_anchor_steam or "steam" in quotes_by_market else None
            for buy_market_id in buy_markets:
                for sell_market_id in sell_markets:
                    if buy_market_id == sell_market_id:
                        continue
                    buy_quote = quotes_by_market.get(buy_market_id)
                    sell_quote = quotes_by_market.get(sell_market_id)
                    if buy_quote is None or sell_quote is None:
                        continue
                    row = {"name": item_name}
                    row.update(
                        evaluate_directed_pair(
                            buy_quote,
                            sell_quote,
                            anchor,
                            self.settings,
                            include_buy_fees=request.include_buy_fees,
                            include_sell_fees=request.include_sell_fees,
                            target_quantity=request.target_quantity,
                        )
                    )
                    rows.append(row)
        return rows

    async def _refresh_top_rows(self, request: ScanRequest, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        top_n = request.refresh_top_n if request.refresh_top_n is not None else self.settings.final_refresh_top_n
        if top_n <= 0 or not rows:
            return rows

        top_rows = rows[:top_n]
        item_names = list(dict.fromkeys(row.get("name") for row in top_rows if row.get("name")))
        market_ids = list(
            dict.fromkeys(
                market_id
                for row in top_rows
                for market_id in (row.get("buy_market"), row.get("sell_market"))
                if market_id
            )
        )
        include_anchor_steam = request.include_anchor_steam and "steam" not in market_ids
        refreshed_matrix = await self._fetch_quotes(
            item_names,
            market_ids,
            include_anchor_steam,
            force_refresh=True,
        )
        refreshed_matrix = await self._convert_matrix_to_rub(refreshed_matrix)

        replacements: dict[tuple[str, str, str], dict[str, Any]] = {}
        for original in top_rows:
            item_name = original.get("name")
            buy_market_id = original.get("buy_market")
            sell_market_id = original.get("sell_market")
            if not item_name or not buy_market_id or not sell_market_id:
                continue

            quotes_by_market = refreshed_matrix.get(item_name, {})
            buy_quote = quotes_by_market.get(buy_market_id)
            sell_quote = quotes_by_market.get(sell_market_id)
            anchor = quotes_by_market.get("steam") if request.include_anchor_steam or "steam" in quotes_by_market else None
            if buy_quote is None or sell_quote is None:
                updated = dict(original)
                updated["final_refresh_status"] = "failed"
            else:
                updated = {"name": item_name}
                updated.update(
                    evaluate_directed_pair(
                        buy_quote,
                        sell_quote,
                        anchor,
                        self.settings,
                        include_buy_fees=request.include_buy_fees,
                        include_sell_fees=request.include_sell_fees,
                        target_quantity=request.target_quantity,
                    )
                )
                updated["final_refresh_status"] = "confirmed"

            replacements[(item_name, buy_market_id, sell_market_id)] = updated

        refreshed_rows: list[dict[str, Any]] = []
        for row in rows:
            key = (row.get("name"), row.get("buy_market"), row.get("sell_market"))
            refreshed_rows.append(replacements.get(key, row))
        return refreshed_rows

    def _filter_rows(self, request: ScanRequest, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        filtered: list[dict[str, Any]] = []
        for row in rows:
            entry_price = row.get("net_buy") if row.get("net_buy") is not None else row.get("buy_price")
            if request.profitable_only and (row.get("hold_adjusted_profit") or 0) <= 0:
                continue
            if request.min_spread_pct > 0 and (row.get("diff_pct") or 0) < request.min_spread_pct:
                continue
            if row.get("risk_score") is not None and (row.get("risk_score") or 0) > request.max_risk_score:
                continue
            if request.min_deal_price is not None and (entry_price is None or entry_price < request.min_deal_price):
                continue
            if request.max_deal_price is not None and (entry_price is None or entry_price > request.max_deal_price):
                continue
            filtered.append(row)
        return filtered

    def _best_rows_per_item(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            grouped[row.get("name") or ""].append(row)

        best_rows: list[dict[str, Any]] = []
        for item_name in sorted(grouped):
            best_rows.append(
                max(
                    grouped[item_name],
                    key=lambda row: (
                        row.get("hold_adjusted_profit") if row.get("hold_adjusted_profit") is not None else -10**9,
                        row.get("net_profit_now") if row.get("net_profit_now") is not None else -10**9,
                        row.get("diff_pct") if row.get("diff_pct") is not None else -10**9,
                    ),
                )
            )
        return best_rows
