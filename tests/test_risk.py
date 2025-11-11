"""测试 RiskManager 模块."""
import pytest
from datetime import datetime
from hl_binance_sync.risk import RiskManager
from hl_binance_sync.hyperliquid_client import HyperliquidTrade


def create_test_trade(symbol: str, size: float, side: str = "BUY") -> HyperliquidTrade:
    """创建测试交易对象."""
    return HyperliquidTrade(
        tx_id=f"test-{symbol}-{size}",
        symbol=symbol,
        side=side,
        size=size,
        price=50000,
        leverage=None,
        timestamp=datetime.utcnow(),
        raw={}
    )


def test_risk_manager_allowed_symbols():
    """测试白名单功能."""
    manager = RiskManager(allowed_symbols=["BTC", "ETH"])
    
    # 允许的交易
    trade_btc = create_test_trade("BTC", 1000)
    assert manager.validate(trade_btc) is True
    
    # 被拒绝的交易（不在白名单）
    trade_doge = create_test_trade("DOGE", 1000)
    assert manager.validate(trade_doge) is False


def test_risk_manager_blocked_symbols():
    """测试黑名单功能."""
    manager = RiskManager(blocked_symbols=["DOGE", "SHIB"])
    
    trade_doge = create_test_trade("DOGE", 1000)
    assert manager.validate(trade_doge) is False
    
    trade_btc = create_test_trade("BTC", 1000)
    assert manager.validate(trade_btc) is True


def test_risk_manager_max_notional():
    """测试最大资金限制."""
    manager = RiskManager(max_notional=5000)
    
    # 应该通过
    trade_small = create_test_trade("BTC", 3000)
    assert manager.validate(trade_small) is True
    
    # 应该被拒绝
    trade_large = create_test_trade("BTC", 10000)
    assert manager.validate(trade_large) is False


def test_risk_manager_max_order_notional():
    """测试单笔订单最大金额."""
    manager = RiskManager(max_order_notional=2000)
    
    # 应该通过
    trade_small = create_test_trade("BTC", 1000)
    assert manager.validate(trade_small) is True
    
    # 应该被拒绝
    trade_large = create_test_trade("BTC", 5000)
    assert manager.validate(trade_large) is False


def test_risk_manager_no_limits():
    """测试没有限制时的行为."""
    manager = RiskManager()
    
    trade = create_test_trade("BTC", 100000)
    assert manager.validate(trade) is True


def test_risk_manager_multiple_checks():
    """测试多个检查条件组合."""
    manager = RiskManager(
        allowed_symbols=["BTC", "ETH"],
        max_notional=10000,
        max_order_notional=5000
    )
    
    # 所有条件都满足
    trade_1 = create_test_trade("BTC", 3000)
    assert manager.validate(trade_1) is True
    
    # 币种不在白名单
    trade_2 = create_test_trade("DOGE", 3000)
    assert manager.validate(trade_2) is False
    
    # 超过单笔限制
    trade_3 = create_test_trade("BTC", 8000)
    assert manager.validate(trade_3) is False
    
    # 超过总资产限制
    trade_4 = create_test_trade("BTC", 15000)
    assert manager.validate(trade_4) is False


def test_risk_manager_effective_notional_override():
    """当提供 effective_notional 时应按缩放后金额判断."""
    manager = RiskManager(max_order_notional=100)

    trade = create_test_trade("BTC", 1000)

    assert manager.validate(trade, effective_notional=50) is True
    assert manager.validate(trade, effective_notional=150) is False
