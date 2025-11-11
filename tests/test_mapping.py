"""测试 SymbolMapper 模块."""
import pytest
from hl_binance_sync.mapping import SymbolMapper, build_order_payload
from hl_binance_sync.hyperliquid_client import HyperliquidTrade
from datetime import datetime


def test_symbol_mapping_with_overrides():
    """测试带自定义映射的币种转换."""
    overrides = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
    mapper = SymbolMapper(symbol_overrides=overrides)
    
    assert mapper.to_binance_symbol("BTC") == "BTCUSDT"
    assert mapper.to_binance_symbol("ETH") == "ETHUSDT"
    assert mapper.to_binance_symbol("SOL") == "SOLUSDT"  # 默认添加 USDT


def test_symbol_mapping_default():
    """测试默认币种映射."""
    mapper = SymbolMapper()
    
    assert mapper.to_binance_symbol("BTC") == "BTCUSDT"
    assert mapper.to_binance_symbol("ETH") == "ETHUSDT"


def test_side_mapping():
    """测试方向映射."""
    mapper = SymbolMapper()
    
    assert mapper.to_binance_side("B") == "BUY"
    assert mapper.to_binance_side("BUY") == "BUY"
    assert mapper.to_binance_side("LONG") == "BUY"
    
    assert mapper.to_binance_side("S") == "SELL"
    assert mapper.to_binance_side("SELL") == "SELL"
    assert mapper.to_binance_side("SHORT") == "SELL"


def test_build_order_payload():
    """测试构建订单负载."""
    trade = HyperliquidTrade(
        tx_id="test-1",
        symbol="BTC",
        side="BUY",
        size=1000,
        price=50000,
        leverage=None,
        timestamp=datetime.utcnow(),
        raw={}
    )
    
    mapper = SymbolMapper()
    payload = build_order_payload(trade, mapper)

    assert payload["symbol"] == "BTCUSDT"
    assert payload["side"] == "BUY"
    assert payload["order_type"] == "MARKET"
    assert "quote_order_qty" in payload
    assert payload["quote_order_qty"] == pytest.approx(1000)


def test_build_order_payload_with_leverage():
    """测试带杠杆的订单."""
    trade = HyperliquidTrade(
        tx_id="test-2",
        symbol="ETH",
        side="BUY",
        size=500,
        price=3000,
        leverage=5.0,
        timestamp=datetime.utcnow(),
        raw={}
    )
    
    mapper = SymbolMapper()
    payload = build_order_payload(trade, mapper)

    assert payload["symbol"] == "ETHUSDT"
    assert payload["leverage"] == 5
    assert "quantity" in payload


def test_build_order_payload_unmapped_symbol():
    """测试无法映射的币种 - 会自动添加 USDT 后缀."""
    trade = HyperliquidTrade(
        tx_id="test-3",
        symbol="UNKNOWN",
        side="BUY",
        size=1000,
        price=1,
        leverage=None,
        timestamp=datetime.utcnow(),
        raw={}
    )
    
    # 创建自定义映射器
    mapper = SymbolMapper(symbol_overrides={})
    
    # 对于未知符号，mapper 会自动添加 USDT 后缀
    payload = build_order_payload(trade, mapper)

    assert payload["symbol"] == "UNKNOWNUSDT"
    assert payload["side"] == "BUY"
    assert payload["quote_order_qty"] == pytest.approx(1000)
