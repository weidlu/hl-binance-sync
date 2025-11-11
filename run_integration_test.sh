#!/bin/bash
# 集成测试运行脚本 - 自动设置环境变量并运行测试

set -e  # 遇到错误立即退出

echo "🚀 启动集成测试..."

# 设置环境变量
# ⚠️ 重要：请先运行 source setup_env.sh 来设置环境变量
# 或者手动设置以下环境变量：
# # API密钥已移除，请使用环境变量
# # API密钥已移除，请使用环境变量
: "${BINANCE_TESTNET_SPOT_API_KEY:?错误: 请设置 BINANCE_TESTNET_SPOT_API_KEY 环境变量}"
: "${BINANCE_TESTNET_SPOT_API_SECRET:?错误: 请设置 BINANCE_TESTNET_SPOT_API_SECRET 环境变量}"
# 如需测试 Futures 请填入专用的测试网密钥
: "${BINANCE_TESTNET_FUTURES_API_KEY:=}"
: "${BINANCE_TESTNET_FUTURES_API_SECRET:=}"

echo "✅ Spot 测试网环境变量已设置"
if [ -n "$BINANCE_TESTNET_FUTURES_API_KEY" ]; then
  echo "✅ Futures 测试网环境变量已检测"
else
  echo "⚠️ 未检测到 Futures 测试网密钥，如需测试永续合约请设置 BINANCE_TESTNET_FUTURES_API_KEY/SECRET"
fi

# 验证配置
echo ""
echo "🔍 验证配置..."
python -c "
from hl_binance_sync.config import load_config
from pathlib import Path

try:
    config = load_config(Path('config.test.yaml'))
    print('✅ 配置文件加载成功!')
    spot = config.binance.resolved_spot()
    fut = config.binance.resolved_futures()
    print(f'   Spot Key: {spot.api_key[:10]}... -> {spot.base_url}')
    print(f'   Futures Key: {fut.api_key[:10]}... -> {fut.base_url}')
    print(f'   使用测试网: {config.binance.use_testnet}')
    addr_cfg = config.hyperliquid_addresses[0]
    print(f'   监听地址: {addr_cfg.address}')
    print(f'   Copy mode: {addr_cfg.copy.mode}')
    if addr_cfg.copy.mode == "ratio":
        print(f'   Copy ratio: {addr_cfg.copy.ratio}')
    if addr_cfg.copy.mode == "fixed":
        print(f'   Fixed notional: {addr_cfg.copy.fixed_notional}')
    print(f'   Follow open positions: {addr_cfg.follow_open_positions}')
except Exception as e:
    print(f'❌ 配置加载失败: {e}')
    exit(1)
"

echo ""
echo "🏃 启动服务..."
echo "   按 Ctrl+C 停止服务"
echo ""

# 运行服务
python -m hl_binance_sync.main config.test.yaml --log-level DEBUG
