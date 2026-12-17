#!/usr/bin/env python3
"""拉取 2021-12-31 市值前30币种 2019-01-01~2021-12-31 的币安现货日线，存 CSV

名单依据 CMC 2021-12-30 快照 + NTU 2021-12-05 数据集 + CoinGecko 2021 年报交叉验证；
稳定币（USDT/USDC/BUSD/UST/DAI）与 WBTC（1:1 跟随 BTC）价格无独立走势，不纳入图表。

用法: python3 fetch_top30_klines.py
"""

import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

REST_BASE = "https://data-api.binance.vision"   # 币安公开行情镜像，本机可直连
GATE_BASE = "https://api.gateio.ws"             # Gate.io，CRO 已从币安下架故用此源
START_MS = 1546300800000   # 2019-01-01T00:00:00Z
END_MS = 1640995199999     # 2021-12-31T23:59:59Z
STEP_MS = 86400000

# 币安交易对数据缺口：BCHUSDT 仅从 2019-11-28 起，缺口用 BCHABCUSDT（同链旧符号）补
ALT_SYMBOL = {"BCHUSDT": "BCHABCUSDT"}
# 币安无此币种，从 Gate.io 拉：(币安风格符号, Gate 交易对, 名次)
GATE_PAIRS = [("CROUSDT", "CRO_USDT", 15)]

# 2021-12-31 市值榜（剔除 5 个稳定币与 WBTC），(币安交易对, 榜单名次)
SYMBOLS = [
    ("BTCUSDT", 1), ("ETHUSDT", 2), ("BNBUSDT", 3), ("SOLUSDT", 5),
    ("ADAUSDT", 6), ("XRPUSDT", 8), ("LUNAUSDT", 9), ("DOTUSDT", 10),
    ("AVAXUSDT", 11), ("DOGEUSDT", 12), ("SHIBUSDT", 13), ("MATICUSDT", 14),
    ("ALGOUSDT", 18), ("LTCUSDT", 19), ("UNIUSDT", 20),
    ("LINKUSDT", 22), ("NEARUSDT", 24), ("BCHUSDT", 25), ("TRXUSDT", 26),
    ("XLMUSDT", 27), ("ATOMUSDT", 28), ("FILUSDT", 29), ("FTMUSDT", 30),
    ("AXSUSDT", 30),
]

CSV_HEADER = ["open_time_ms", "open_time", "open", "high", "low", "close",
              "volume", "close_time"]


def fmt_time(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def fetch_page(symbol: str, start_ms: int) -> list:
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval=1d"
           f"&startTime={start_ms}&limit=1000")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  [重试] {e}")
            time.sleep(2 * (attempt + 1))


def fetch_gate(pair: str) -> list:
    """Gate.io 日线，返回币安 kline 格式 [[t, o, h, l, c, v, ...], ...]。

    Gate 对单次请求覆盖的区间长度有限制（过长返回 400），按 200 天分块抓取。
    """
    rows, chunk_s, cur = [], 200 * 86400, START_MS // 1000
    while cur <= END_MS // 1000:
        url = (f"{GATE_BASE}/api/v4/spot/candlesticks?currency_pair={pair}"
               f"&interval=1d&from={cur}&to={cur + chunk_s - 1}")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=20) as resp:
                    raw = json.loads(resp.read().decode())
                # Gate 行: [t, quote_vol, close, high, low, open, base_vol]
                rows += [[int(r[0]) * 1000, r[5], r[3], r[4], r[2], r[6]]
                         for r in raw]
                break
            except Exception as e:
                if attempt == 2:
                    raise
                print(f"  [重试] {e}")
                time.sleep(2 * (attempt + 1))
        cur += chunk_s
        time.sleep(0.2)
    rows.sort(key=lambda r: r[0])
    return [r for r in rows if START_MS <= r[0] <= END_MS]


def fetch_symbol(symbol: str, out_dir: str) -> tuple:
    rows, start = [], START_MS
    while start <= END_MS:
        batch = fetch_page(symbol, start)
        if not batch:
            break
        rows += batch
        last_t = batch[-1][0]
        if last_t > END_MS or len(batch) < 1000:
            break
        start = last_t + STEP_MS
        time.sleep(0.35)
    rows = [r for r in rows if START_MS <= r[0] <= END_MS]
    # 缺口补丁：如 BCHUSDT 用 BCHABCUSDT 补 2019 段
    alt = ALT_SYMBOL.get(symbol)
    if alt and rows and rows[0][0] > START_MS:
        gap = fetch_page(alt, START_MS)
        gap = [r for r in gap if START_MS <= r[0] < rows[0][0]]
        rows = gap + rows
        print(f"  [{alt} 补 {len(gap)} 根] ", end="")
    path = os.path.join(out_dir, f"{symbol}_1d.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for r in rows:
            w.writerow([r[0], fmt_time(r[0]), r[1], r[2], r[3], r[4], r[5],
                        fmt_time(r[6])])
    if rows:
        return len(rows), fmt_time(rows[0][0]), fmt_time(rows[-1][0])
    return 0, "-", "-"


def main():
    out_dir = os.path.join("data", "top30_2021")
    os.makedirs(out_dir, exist_ok=True)
    print(f"共 {len(SYMBOLS) + len(GATE_PAIRS)} 个币种，区间 2019-01-01 ~ 2021-12-31")
    for symbol, rank in SYMBOLS:
        sys.stdout.write(f"[{rank:>2}] {symbol:<12} ")
        sys.stdout.flush()
        try:
            n, first, last = fetch_symbol(symbol, out_dir)
            print(f"{n:>4} 根  {first} ~ {last}")
        except Exception as e:
            print(f"失败: {e}")
    for symbol, pair, rank in GATE_PAIRS:
        sys.stdout.write(f"[{rank:>2}] {symbol:<12} (Gate.io) ")
        sys.stdout.flush()
        try:
            rows = fetch_gate(pair)
            path = os.path.join(out_dir, f"{symbol}_1d.csv")
            with open(path, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(CSV_HEADER)
                for r in rows:
                    w.writerow([r[0], fmt_time(r[0]), r[1], r[2], r[3], r[4],
                                r[5], fmt_time(r[0] + STEP_MS - 1)])
            if rows:
                print(f"{len(rows):>4} 根  {fmt_time(rows[0][0])} ~ {fmt_time(rows[-1][0])}")
            else:
                print("无数据")
        except Exception as e:
            print(f"失败: {e}")


if __name__ == "__main__":
    main()
