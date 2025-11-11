import argparse
from binance.um_futures import UMFutures

def main():
    p = argparse.ArgumentParser(description="Query Binance USDⓈ-M Futures positions (testnet).")
    p.add_argument("--api-key", required=True)
    p.add_argument("--api-secret", required=True)
    p.add_argument("--symbol", default=None, help="e.g. BTCUSDT; omit to list all")
    p.add_argument("--testnet", action="store_true", default=True)
    args = p.parse_args()

    base = "https://testnet.binancefuture.com" if args.testnet else "https://fapi.binance.com"
    client = UMFutures(key=args.api_key, secret=args.api_secret, base_url=base)

    if args.symbol:
        data = client.get_position_risk(symbol=args.symbol.upper())
    else:
        data = client.get_position_risk()

    # 仅展示关键字段
    rows = data if isinstance(data, list) else [data]
    for r in rows:
        sym = r.get("symbol")
        pos = float(r.get("positionAmt", "0"))
        if pos == 0:
            continue
        print(f"{sym}: amt={pos}, entry={r.get('entryPrice')}, lev={r.get('leverage')}, "
              f"upl={r.get('unRealizedProfit')}, side={'LONG' if pos>0 else 'SHORT'}")

if __name__ == "__main__":
    main()