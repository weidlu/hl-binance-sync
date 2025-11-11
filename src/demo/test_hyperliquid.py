"""测试 Hyperliquid 客户端连接和功能"""
import asyncio
import logging
import argparse
from pathlib import Path
import sys

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from hl_binance_sync.hyperliquid_client import HyperliquidClient, HyperliquidTrade

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


async def test_fetch_trades_real_address(address: str):
    """测试从真实 Hyperliquid 地址获取交易"""
    logger.info(f"开始测试 Hyperliquid 客户端...")
    logger.info(f"测试地址: {address}")
    
    try:
        # 创建客户端
        client = HyperliquidClient()
        logger.info("✅ 客户端创建成功")
        
        # 获取交易记录
        logger.info("正在获取交易记录...")
        trades = await client.fetch_trades(address)
        
        logger.info(f"✅ 成功获取 {len(trades)} 笔交易")
        
        # 显示最近的几笔交易
        if trades:
            logger.info("\n最近 3 笔交易:")
            for i, trade in enumerate[HyperliquidTrade](trades[:3], 1):
                logger.info(f"\n交易 {i}:")
                logger.info(f"  Symbol: {trade.symbol}")
                logger.info(f"  Side: {trade.side}")
                logger.info(f"  Size: {trade.size}")
                logger.info(f"  Price: {trade.price}")
                logger.info(f"  Timestamp: {trade.timestamp}")
                logger.info(f"  TX ID: {trade.tx_id}")
        else:
            logger.info("⚠️  该地址暂无交易记录")
        
        # 关闭客户端
        await client.aclose()
        logger.info("✅ 测试完成")
        
    except Exception as e:
        logger.error(f"❌ 测试失败: {e}", exc_info=True)


async def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='测试 Hyperliquid 客户端')
    parser.add_argument('--address', '-a', 
                       type=str, 
                       help='Hyperliquid 钱包地址',
                       default=None)
    
    args = parser.parse_args()
    
    # 如果没有提供地址，使用示例地址并询问用户
    test_address = args.address or "0xE7c6C5339e715E474D9Bac0CFAc5Db5876133B08"
    
    print("\n" + "="*60)
    print("Hyperliquid 客户端测试")
    print("="*60)
    print(f"\n将测试地址: {test_address}")
    
    if not args.address:
        print("\n提示：")
        print("1. 确保已安装 hyperliquid-python-sdk")
        print("2. 网络连接正常")
        print("3. 使用 --address 参数指定真实地址")
        print("\n" + "="*60 + "\n")
        
        # 等待用户确认
        user_input = input("是否继续？(y/n): ").strip().lower()
        if user_input != 'y':
            print("测试已取消")
            return
    
    await test_fetch_trades_real_address(test_address)


if __name__ == "__main__":
    asyncio.run(main())

