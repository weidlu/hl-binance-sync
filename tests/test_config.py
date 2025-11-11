"""测试配置加载模块."""
import pytest
import tempfile
from pathlib import Path
import yaml
from hl_binance_sync.config import (
    load_config,
    SyncConfig,
    BinanceConfig,
    BinanceCredentialConfig,
    RiskConfig,
    HyperliquidAddressConfig,
    DatabaseConfig,
)


def test_load_config_minimal():
    """测试加载最小配置."""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
        config_data = {
            'hyperliquid_addresses': [
                {'address': '0xTest123'}
            ]
        }
        yaml.dump(config_data, f)
        config_path = Path(f.name)
    
    try:
        config = load_config(config_path)
        assert config is not None
        assert len(config.hyperliquid_addresses) == 1
        assert config.hyperliquid_addresses[0].address == '0xTest123'
        assert config.hyperliquid_addresses[0].copy.mode == 'mirror'
        assert config.hyperliquid_addresses[0].follow_open_positions is False
        assert config.binance is None
    finally:
        config_path.unlink(missing_ok=True)


def test_load_config_full():
    """测试加载完整配置."""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
        config_data = {
            'hyperliquid_addresses': [
                {
                    'address': '0xTest123',
                    'poll_interval': 5.0,
                    'enabled': True,
                    'copy': {
                        'mode': 'ratio',
                        'ratio': 0.2
                    },
                    'follow_open_positions': True
                }
            ],
            'binance': {
                'spot': {
                    'api_key': 'spot_key',
                    'api_secret': 'spot_secret',
                },
                'futures': {
                    'api_key': 'fut_key',
                    'api_secret': 'fut_secret',
                },
                'use_testnet': True,
                'recv_window': 10000
            },
            'risk': {
                'max_notional': 10000,
                'max_order_notional': 2000,
                'allowed_symbols': ['BTC', 'ETH']
            },
            'websocket': False,
            'database': {
                'host': '127.0.0.1',
                'port': 3307,
                'user': 'tester',
                'password': 'secret',
                'name': 'test_db',
                'charset': 'utf8mb4'
            }
        }
        yaml.dump(config_data, f)
        config_path = Path(f.name)
    
    try:
        config = load_config(config_path)
        
        # 检查 Hyperliquid 地址配置
        assert len(config.hyperliquid_addresses) == 1
        assert config.hyperliquid_addresses[0].address == '0xTest123'
        assert config.hyperliquid_addresses[0].poll_interval == 5.0
        assert config.hyperliquid_addresses[0].enabled is True
        assert config.hyperliquid_addresses[0].copy.mode == 'ratio'
        assert config.hyperliquid_addresses[0].copy.ratio == 0.2
        assert config.hyperliquid_addresses[0].follow_open_positions is True

        # 检查 Binance 配置
        assert config.binance is not None
        assert config.binance.spot.api_key == 'spot_key'
        assert config.binance.use_testnet is True
        assert config.binance.recv_window == 10000
        assert config.binance.futures is not None
        assert config.binance.futures.api_key == 'fut_key'
        
        # 检查风险配置
        assert config.risk.max_notional == 10000
        assert config.risk.max_order_notional == 2000
        assert config.risk.allowed_symbols == ['BTC', 'ETH']

        # 检查其他设置
        assert config.websocket is False
        assert config.database is not None
        assert config.database.host == '127.0.0.1'
        assert config.database.port == 3307
        assert config.database.user == 'tester'
        assert config.database.password == 'secret'
        assert config.database.name == 'test_db'
    finally:
        config_path.unlink(missing_ok=True)


def test_load_config_multiple_addresses():
    """测试加载多个地址配置."""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
        config_data = {
            'hyperliquid_addresses': [
                {'address': '0xAddr1', 'enabled': True},
                {'address': '0xAddr2', 'enabled': False},
            ]
        }
        yaml.dump(config_data, f)
        config_path = Path(f.name)
    
    try:
        config = load_config(config_path)
        assert len(config.hyperliquid_addresses) == 2
        assert config.hyperliquid_addresses[0].enabled is True
        assert config.hyperliquid_addresses[1].enabled is False
    finally:
        config_path.unlink(missing_ok=True)


def test_load_config_risk_config():
    """测试风险配置的加载."""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
        config_data = {
            'hyperliquid_addresses': [{'address': '0xTest'}],
            'risk': {
                'blocked_symbols': ['DOGE', 'SHIB']
            }
        }
        yaml.dump(config_data, f)
        config_path = Path(f.name)
    
    try:
        config = load_config(config_path)
        assert config.risk.blocked_symbols == ['DOGE', 'SHIB']
    finally:
        config_path.unlink(missing_ok=True)


def test_binance_config_backwards_compatibility():
    """旧版平铺的 api_key/api_secret 依然可被解析."""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
        yaml.dump(
            {
                'hyperliquid_addresses': [{'address': '0xTest'}],
                'binance': {
                    'api_key': 'legacy_key',
                    'api_secret': 'legacy_secret',
                },
            },
            f,
        )
        config_path = Path(f.name)

    try:
        config = load_config(config_path)
        assert config.binance is not None
        assert config.binance.spot.api_key == 'legacy_key'
        spot = config.binance.resolved_spot()
        fut = config.binance.resolved_futures()
        assert spot.base_url.endswith('binance.com')
        assert fut.base_url.endswith('binance.com')
    finally:
        config_path.unlink(missing_ok=True)


def test_binance_config_resolved_base_url():
    """测试 Binance 配置的 base_url 解析."""
    # 测试网
    cfg_testnet = BinanceConfig(
        spot=BinanceCredentialConfig(api_key='test', api_secret='test'),
        use_testnet=True,
    )
    assert cfg_testnet.resolved_spot().base_url == 'https://testnet.binance.vision'
    assert cfg_testnet.resolved_futures().base_url == 'https://testnet.binancefuture.com'

    # 正式网
    cfg_main = BinanceConfig(
        spot=BinanceCredentialConfig(api_key='test', api_secret='test'),
        use_testnet=False,
    )
    assert cfg_main.resolved_spot().base_url == 'https://api.binance.com'
    assert cfg_main.resolved_futures().base_url == 'https://fapi.binance.com'
