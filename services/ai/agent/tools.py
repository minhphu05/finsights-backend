from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import grpc
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class StrictArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchNewsArgs(StrictArgs):
    query: str = Field(min_length=1, max_length=160)
    symbol: str | None = Field(default=None, pattern=r"^[A-Za-z0-9.-]{1,12}$")
    limit: int = Field(default=5, ge=1, le=5)


class GetStockArgs(StrictArgs):
    symbol: str = Field(pattern=r"^[A-Za-z0-9.-]{1,12}$")


class GetCandlesArgs(StrictArgs):
    symbol: str = Field(pattern=r"^[A-Za-z0-9.-]{1,12}$")
    range: str = Field(default="1M", pattern=r"^(1D|1M|3M|6M|1Y)$")
    limit: int = Field(default=90, ge=1, le=365)


class ChangeWatchlistArgs(StrictArgs):
    symbol: str = Field(pattern=r"^[A-Za-z0-9.-]{1,12}$")


class SearchKnowledgeArgs(StrictArgs):
    query: str = Field(min_length=3, max_length=300)
    limit: int = Field(default=5, ge=1, le=5)


@dataclass
class ToolContext:
    user_id: str
    authorization: str
    market_client: Any
    user_client: Any
    rag_search: Any = None
    original_request: str = ""


TOOLS: list[dict[str, Any]] = [
    {"type": "function", "function": {"name": "search_financial_news", "description":
        "Search indexed Finsights financial news. Use this for recent company and market news; cite returned publisher URLs.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "minLength": 1, "maxLength": 160},
            "symbol": {"type": "string", "pattern": "^[A-Za-z0-9.-]{1,12}$"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 5}}, "required": ["query"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "get_stock", "description":
        "Read the latest available Finsights quote and listed-company facts for one Vietnamese ticker.",
        "parameters": {"type": "object", "properties": {
            "symbol": {"type": "string", "pattern": "^[A-Za-z0-9.-]{1,12}$"}}, "required": ["symbol"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "get_stock_candles", "description":
        "Read historical OHLCV candles already available in Finsights. Do not infer missing prices.",
        "parameters": {"type": "object", "properties": {
            "symbol": {"type": "string", "pattern": "^[A-Za-z0-9.-]{1,12}$"},
            "range": {"type": "string", "enum": ["1D", "1M", "3M", "6M", "1Y"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 365}}, "required": ["symbol"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "list_market_indices", "description":
        "Read the latest available Vietnamese market-index values from Finsights.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "search_knowledge", "description":
        "Search grounded financial-news and reference chunks stored in Oracle Autonomous Database. Use when the question needs context beyond a latest quote.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "minLength": 3, "maxLength": 300},
            "limit": {"type": "integer", "minimum": 1, "maximum": 5}}, "required": ["query"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "add_to_watchlist", "description":
        "Add a ticker to the authenticated user's watchlist only when the user explicitly asks to add or follow it. This changes the user's account setting; never infer consent.",
        "parameters": {"type": "object", "properties": {
            "symbol": {"type": "string", "pattern": "^[A-Za-z0-9.-]{1,12}$"}}, "required": ["symbol"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "remove_from_watchlist", "description":
        "Remove a ticker from the authenticated user's watchlist only when the user explicitly asks to unfollow or remove it. This changes the user's account setting; never infer consent.",
        "parameters": {"type": "object", "properties": {
            "symbol": {"type": "string", "pattern": "^[A-Za-z0-9.-]{1,12}$"}}, "required": ["symbol"], "additionalProperties": False}}},
]


def _explicitly_requests_action(text: str, action: str, symbol: str) -> bool:
    normalized = " ".join(text.casefold().split())
    if action == "add":
        intent = bool(re.search(r"\b(thêm|theo dõi|add|follow)\b", normalized) and
                      re.search(r"\b(watchlist|danh sách theo dõi|theo dõi)\b", normalized))
    else:
        intent = bool(re.search(r"\b(xóa|xoá|bỏ theo dõi|remove|unfollow)\b", normalized) and
                      re.search(r"\b(watchlist|danh sách theo dõi|theo dõi)\b", normalized))
    ticker = re.escape(symbol.casefold())
    return intent and bool(re.search(rf"(?<![a-z0-9]){ticker}(?![a-z0-9])", normalized))


class ToolRegistry:
    def definitions(self, context: ToolContext) -> list[dict[str, Any]]:
        unavailable = set()
        if context.market_client is None:
            unavailable.update({"search_financial_news", "get_stock", "get_stock_candles", "list_market_indices"})
        if context.rag_search is None:
            unavailable.add("search_knowledge")
        if context.user_client is None or not context.authorization:
            unavailable.update({"add_to_watchlist", "remove_from_watchlist"})
        return [tool for tool in TOOLS if tool["function"]["name"] not in unavailable]

    async def execute(self, name: str, raw_arguments: str, context: ToolContext) -> dict[str, Any]:
        try:
            arguments = json.loads(raw_arguments or "{}")
            if not isinstance(arguments, dict):
                return {"error": "Tool arguments must be a JSON object."}
            if name == "search_financial_news":
                args = SearchNewsArgs.model_validate(arguments)
                return await self._search_news(args, context)
            if name == "get_stock":
                args = GetStockArgs.model_validate(arguments)
                return await self._get_stock(args, context)
            if name == "get_stock_candles":
                args = GetCandlesArgs.model_validate(arguments)
                return await self._get_candles(args, context)
            if name == "list_market_indices":
                if arguments:
                    return {"error": "This tool accepts no arguments."}
                return await self._list_indices(context)
            if name == "search_knowledge":
                args = SearchKnowledgeArgs.model_validate(arguments)
                if context.rag_search is None:
                    return {"status": "not_configured", "results": []}
                return {"results": await context.rag_search(args.query, args.limit)}
            if name == "add_to_watchlist":
                args = ChangeWatchlistArgs.model_validate(arguments)
                if not _explicitly_requests_action(context.original_request, "add", args.symbol):
                    return {"error": "The user did not explicitly request a watchlist change."}
                return await self._change_watchlist("add", args.symbol, context)
            if name == "remove_from_watchlist":
                args = ChangeWatchlistArgs.model_validate(arguments)
                if not _explicitly_requests_action(context.original_request, "remove", args.symbol):
                    return {"error": "The user did not explicitly request a watchlist change."}
                return await self._change_watchlist("remove", args.symbol, context)
            return {"error": "Unknown tool."}
        except ValidationError as exc:
            return {"error": "Tool arguments failed validation.", "fields": [e["loc"] for e in exc.errors()]}
        except (json.JSONDecodeError, TypeError, ValueError):
            return {"error": "Tool arguments are invalid JSON."}
        except grpc.aio.AioRpcError as exc:
            return {"error": f"Backend tool unavailable ({exc.code().name})."}
        except Exception:
            return {"error": "Tool execution failed."}

    async def _search_news(self, args: SearchNewsArgs, context: ToolContext) -> dict[str, Any]:
        if context.market_client is None:
            return {"error": "Market service is unavailable."}
        from finsights.v1 import market_pb2
        response = await context.market_client.ListNews(market_pb2.ListNewsRequest(
            query=args.query, symbol=(args.symbol or "").upper(), limit=args.limit,
        ), timeout=5)
        return {"articles": [
            {"slug": article.slug, "title": article.title, "description": article.description,
             "source": article.source_name, "url": article.source_url,
             "published_at_unix_ms": article.published_at_unix_ms,
             "symbols": list(article.symbols), "excerpt": article.body_markdown[:5000]}
            for article in response.articles
        ]}

    async def _get_stock(self, args: GetStockArgs, context: ToolContext) -> dict[str, Any]:
        if context.market_client is None:
            return {"error": "Market service is unavailable."}
        from finsights.v1 import market_pb2
        stock = await context.market_client.GetStock(market_pb2.GetStockRequest(symbol=args.symbol.upper()), timeout=5)
        return {"symbol": stock.symbol, "name": stock.name, "short_name": stock.short_name,
                "sector": stock.sector, "exchange": stock.exchange, "price": stock.price,
                "change_percent": stock.change, "volume": stock.volume, "market_cap": stock.market_cap,
                "quote_at_unix_ms": stock.quote_at_unix_ms}

    async def _get_candles(self, args: GetCandlesArgs, context: ToolContext) -> dict[str, Any]:
        if context.market_client is None:
            return {"error": "Market service is unavailable."}
        from finsights.v1 import market_pb2
        response = await context.market_client.GetStockCandles(market_pb2.GetStockCandlesRequest(
            symbol=args.symbol.upper(), range=args.range, limit=args.limit,
        ), timeout=5)
        return {"symbol": args.symbol.upper(), "candles": [
            {"time_unix_ms": candle.time_unix_ms, "open": candle.open, "high": candle.high,
             "low": candle.low, "close": candle.close, "volume": candle.volume}
            for candle in response.candles
        ]}

    async def _list_indices(self, context: ToolContext) -> dict[str, Any]:
        if context.market_client is None:
            return {"error": "Market service is unavailable."}
        from finsights.v1 import market_pb2
        response = await context.market_client.ListIndices(market_pb2.ListIndicesRequest(), timeout=5)
        return {"indices": [
            {"symbol": item.symbol, "name": item.name, "value": item.value, "change": item.change,
             "change_percent": item.change_percent, "exchange": item.exchange,
             "volume": item.volume, "quote_at_unix_ms": item.quote_at_unix_ms}
            for item in response.indices
        ]}

    async def _change_watchlist(self, action: str, symbol: str, context: ToolContext) -> dict[str, Any]:
        if context.user_client is None or not context.authorization:
            return {"error": "Watchlist actions require an authenticated user."}
        from finsights.v1 import user_pb2
        request = user_pb2.ChangeWatchlistRequest(symbol=symbol.upper())
        metadata = (("authorization", context.authorization),)
        if action == "add":
            response = await context.user_client.AddWatchlistSymbol(request, metadata=metadata, timeout=5)
        else:
            response = await context.user_client.RemoveWatchlistSymbol(request, metadata=metadata, timeout=5)
        return {"action": action, "symbol": symbol.upper(), "watchlist": list(response.symbols)}
