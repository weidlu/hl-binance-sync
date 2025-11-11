#!/bin/bash
# 验证配置是否正确设置

echo "🔍 验证配置..."

# 检查环境变量
missing=0
if [ -z "$BINANCE_TESTNET_SPOT_API_KEY" ]; then
    echo "❌ BINANCE_TESTNET_SPOT_API_KEY 未设置"
    missing=1
fi

if [ -z "$BINANCE_TESTNET_SPOT_API_SECRET" ]; then
    echo "❌ BINANCE_TESTNET_SPOT_API_SECRET 未设置"
    missing=1
fi

if [ $missing -eq 1 ]; then
    echo "   运行: source setup_env.sh"
    exit 1
fi

echo "✅ Spot 测试网环境变量已设置"
echo "   Spot Key: ${BINANCE_TESTNET_SPOT_API_KEY:0:10}..."
echo "   Spot Secret: ${BINANCE_TESTNET_SPOT_API_SECRET:0:10}..."

if [ -n "$BINANCE_TESTNET_FUTURES_API_KEY" ] && [ -n "$BINANCE_TESTNET_FUTURES_API_SECRET" ]; then
    echo "✅ Futures 测试网环境变量已检测"
    echo "   Futures Key: ${BINANCE_TESTNET_FUTURES_API_KEY:0:10}..."
else
    echo "⚠️ 未检测到 Futures 测试网密钥，如需测试永续合约请设置 BINANCE_TESTNET_FUTURES_API_KEY/SECRET"
fi

# 验证配置加载
echo ""
echo "🔍 加载配置文件..."
uv run python -c "
from hl_binance_sync.config import load_config
from pathlib import Path

try:
    config = load_config(Path('config.test.yaml'))
    print('✅ 配置文件加载成功!')
    spot = config.binance.resolved_spot()
    fut = config.binance.resolved_futures()
    print(f'   Spot Key: {spot.api_key[:10]}...')
    print(f'   Spot Base URL: {spot.base_url}')
    print(f'   Futures Key: {fut.api_key[:10]}...')
    print(f'   Futures Base URL: {fut.base_url}')
    print(f'   使用测试网: {config.binance.use_testnet}')
    print(f'   轮询间隔: {config.hyperliquid_addresses[0].poll_interval}秒')
    addr_cfg = config.hyperliquid_addresses[0]
    print(f'   Copy mode: {addr_cfg.copy.mode}')
    if addr_cfg.copy.mode == 'ratio':
        print(f'   Copy ratio: {addr_cfg.copy.ratio}')
    if addr_cfg.copy.mode == 'fixed':
        print(f'   Fixed notional: {addr_cfg.copy.fixed_notional}')
    print(f'   Follow open positions: {addr_cfg.follow_open_positions}')
    if config.database:
        db = config.database
        print(f'   数据库: {db.user}@{db.host}:{db.port}/{db.name}')
    else:
        print('   数据库: 未配置 (请检查 database 节)')
    print('')
    print('🎉 配置验证通过，可以运行集成测试了!')
except Exception as e:
    print(f'❌ 配置加载失败: {e}')
    exit(1)
" || exit 1

echo ""
echo "📝 运行集成测试:"
echo "   python -m hl_binance_sync.main config.test.yaml --log-level DEBUG"
