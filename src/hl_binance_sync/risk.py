"""Risk checks applied prior to forwarding trades to Binance."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from .hyperliquid_client import HyperliquidTrade

logger = logging.getLogger(__name__)


@dataclass
class RiskManager:
    max_notional: Optional[float] = None
    max_order_notional: Optional[float] = None
    allowed_symbols: Optional[list[str]] = None
    blocked_symbols: Optional[list[str]] = None

    def validate(self, trade: HyperliquidTrade, *, effective_notional: Optional[float] = None) -> bool:
        symbol = trade.symbol.upper()

        if self.blocked_symbols and symbol in self.blocked_symbols:
            logger.info("Trade blocked due to blacklist: %s", trade)
            return False
        if self.allowed_symbols and symbol not in self.allowed_symbols:
            logger.info("Trade skipped, not in whitelist: %s", trade)
            return False

        notional = effective_notional if effective_notional is not None else trade.size
        if self.max_notional is not None and notional > self.max_notional:
            logger.info("Trade exceeds portfolio notional limit: %s", trade)
            return False
        if self.max_order_notional is not None and notional > self.max_order_notional:
            logger.info("Trade exceeds single order limit: %s", trade)
            return False
        return True
