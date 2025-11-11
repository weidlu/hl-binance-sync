"""测试 Binance 客户端，支持测试网"""
import asyncio
import logging
import argparse
from pathlib import Path
import sys

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from hl_binance_sync.binance_client import BinanceClient

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


async def test_account_info(client: BinanceClient):
    """测试获取账户信息"""
    try:
        logger.info("正在获取账户信息...")
        
        # 使用 spot 客户端获取账户信息
        def _get_account():
            return client._spot.account()
        
        account = await asyncio.to_thread(_get_account)
        
        logger.info("✅ 账户信息获取成功:")
        logger.info(f"  账户类型: Spot")
        logger.info(f"  交易权限: {account.get('canTrade', 'N/A')}")
        
        # 显示余额
        balances = account.get('balances', [])
        non_zero_balances = [b for b in balances if float(b.get('free', 0)) > 0]
        
        if non_zero_balances:
            logger.info(f"  有余额的资产:")
            for balance in non_zero_balances[:5]:  # 只显示前5个
                logger.info(f"    {balance['asset']}: {balance['free']}")
        else:
            logger.info("  ⚠️  账户余额为零")
            
        return account
    except Exception as e:
        logger.error(f"❌ 获取账户信息失败: {e}", exc_info=True)
        raise


async def test_create_order(
    client: BinanceClient,
    symbol: str,
    side: str,
    quantity: float,
    order_type: str = "MARKET",
    test_mode: bool = True
):
    """测试创建订单"""
    try:
        logger.info(f"测试创建订单:")
        logger.info(f"  Symbol: {symbol}")
        logger.info(f"  Side: {side}")
        logger.info(f"  Type: {order_type}")
        logger.info(f"  Quantity: {quantity}")
        logger.info(f"  测试模式: {test_mode}")
        
        result = await client.create_order(
            symbol=symbol,
            side=side,
            quantity=quantity,
            order_type=order_type
        )
        
        logger.info("✅ 订单创建成功:")
        logger.info(f"  Order ID: {result.get('orderId')}")
        logger.info(f"  Status: {result.get('status')}")
        logger.info(f"  Symbol: {result.get('symbol')}")
        logger.info(f"  Side: {result.get('side')}")
        logger.info(f"  Type: {result.get('type')}")
        logger.info(f"  Executed Qty: {result.get('executedQty', 0)}")
        
        return result
    except Exception as e:
        logger.error(f"❌ 创建订单失败: {e}", exc_info=True)
        raise


async def test_binance_connection(
    api_key: str,
    api_secret: str,
    use_testnet: bool = True,
    test_order: bool = False
):
    """测试 Binance 连接"""
    logger.info("="*60)
    logger.info("Binance 客户端测试")
    logger.info("="*60)
    logger.info(f"使用测试网: {use_testnet}")
    
    try:
        # 创建客户端
        client = BinanceClient(
            api_key=api_key,
            api_secret=api_secret,
            base_url="https://testnet.binance.vision" if use_testnet else "https://api.binance.com"
        )
        logger.info("✅ 客户端创建成功")
        
        # 测试1: 获取账户信息
        await test_account_info(client)
        
        # 测试2: 创建测试订单（可选）
        if test_order:
            logger.info("\n" + "-"*60)
            logger.info("测试创建小额订单...")
            
            # 使用最小的交易量
            result = await test_create_order(
                client,
                symbol="BTCUSDT",
                side="BUY",
                quantity=0.0001,  # 极小的数量
                order_type="MARKET"
            )
            
            logger.info("✅ 测试订单创建成功")
        
        # 关闭客户端
        await client.aclose()
        logger.info("\n" + "="*60)
        logger.info("✅ 所有测试完成")
        
    except Exception as e:
        logger.error(f"❌ 测试失败: {e}", exc_info=True)
        raise


async def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='测试 Binance 客户端（支持测试网）')
    parser.add_argument('--api-key', 
                       type=str,
                       help='Binance API Key',
                       default=None)
    parser.add_argument('--api-secret',
                       type=str,
                       help='Binance API Secret',
                       default=None)
    parser.add_argument('--use-testnet',
                       action='store_true',
                       default=True,
                       help='使用测试网（默认开启）')
    parser.add_argument('--test-order',
                       action='store_true',
                       default=False,
                       help='测试创建实际订单（默认关闭）')
    
    args = parser.parse_args()
    
    # 如果没有提供密钥，从环境变量或配置文件读取
    api_key = args.api_key
    api_secret = args.api_secret
    
    if not api_key or not api_secret:
        import os
        env_candidates = [
            ('BINANCE_TESTNET_SPOT_API_KEY', 'BINANCE_TESTNET_SPOT_API_SECRET'),
            ('BINANCE_TESTNET_API_KEY', 'BINANCE_TESTNET_API_SECRET'),
        ]
        for key_var, secret_var in env_candidates:
            env_key = os.getenv(key_var)
            env_secret = os.getenv(secret_var)
            if env_key and not api_key:
                api_key = env_key
            if env_secret and not api_secret:
                api_secret = env_secret
            if api_key and api_secret:
                break
    
    if not api_key or not api_secret:
        logger.error("❌ 需要提供 API Key 和 Secret")
        logger.error("   方式1: 使用命令行参数")
        logger.error("   python src/demo/test_binance.py --api-key YOUR_KEY --api-secret YOUR_SECRET")
        logger.error("   方式2: 设置环境变量")
        logger.error("   export BINANCE_TESTNET_SPOT_API_KEY=your_key")
        logger.error("   export BINANCE_TESTNET_SPOT_API_SECRET=your_secret")
        logger.error("   方式3: 创建配置文件 config.test.yaml")
        return
    
    # 安全提示
    if args.test_order:
        logger.warning("⚠️  警告: 将创建真实订单（即使使用测试网也会消耗测试资金）")
        user_input = input("\n确认继续？(yes/no): ").strip().lower()
        if user_input != 'yes':
            logger.info("测试已取消")
            return
    
    await test_binance_connection(
        api_key=api_key,
        api_secret=api_secret,
        use_testnet=args.use_testnet,
        test_order=args.test_order
    )


if __name__ == "__main__":
    asyncio.run(main())
