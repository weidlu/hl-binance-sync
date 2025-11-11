"""Mapping utilities translating Hyperliquid payloads into Binance orders."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from .hyperliquid_client import HyperliquidTrade


@dataclass
class SymbolMapper:
    """Simple symbol and direction mapper."""

    symbol_overrides: Dict[str, str]

    def __init__(self, symbol_overrides: Optional[Dict[str, str]] = None) -> None:
        self.symbol_overrides = {k.upper(): v.upper() for k, v in (symbol_overrides or {}).items()}

    def to_binance_symbol(self, symbol: str) -> Optional[str]:
        symbol = symbol.upper()
        if symbol in self.symbol_overrides:
            return self.symbol_overrides[symbol]
        # Hyperliquid perpetuals often use the same ticker as Binance USDT pairs
        return f"{symbol}USDT"

    @staticmethod
    def to_binance_side(side: str) -> str:
        side = side.upper()
        if side in {"B", "BUY", "LONG"}:
            return "BUY"
        if side in {"S", "SELL", "SHORT"}:
            return "SELL"
        return side


def build_order_payload(
    trade: HyperliquidTrade,
    mapper: SymbolMapper,
    *,
    target_notional: Optional[float] = None,
) -> Dict[str, object]:
    symbol = mapper.to_binance_symbol(trade.symbol)
    if not symbol:
        raise ValueError(f"Unable to map symbol {trade.symbol}")
    side = mapper.to_binance_side(trade.side)

    target = target_notional if target_notional is not None else trade.size
    if target is None or target <= 0:
        raise ValueError("Target notional must be positive")

    quantity: Optional[float] = None
    if trade.price and trade.price > 0:
        calculated = target / trade.price
        if 0.000001 <= calculated <= 1_000_000:
            quantity = calculated

    payload: Dict[str, object] = {
        "symbol": symbol,
        "side": side,
        "order_type": "MARKET",
    }

    if trade.leverage:
        payload["leverage"] = int(trade.leverage)
        payload["quantity"] = quantity if quantity is not None else 0.001
    else:
        payload["quote_order_qty"] = target

    return payload
