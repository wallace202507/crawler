#!/usr/bin/env python3
"""拉取 2022-12-31 市值前30币种 2022 全年日线（币安镜像为主，Gate.io 补平台币）

名单依据 CMC 2022-12-31/2023-01-01 历史快照（前14名）+ SHIB #16 CMC 引用 +
年末市值重建交叉验证；稳定币 USDT/USDC/BUSD/DAI 与 WBTC（1:1 跟随 BTC）不纳入。
第 28-30 名边界（OKB/QNT/ALGO vs APE/NEAR/VET/FIL）各来源有分歧，按市值重建取值。

用法: python3 fetch_top30_2022.py
"""

import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

REST_BASE = "https://data-api.binance.vision"
GATE_BASE = "https://api.gateio.ws"
START_MS = 1640995200000   # 2022-01-01T00:00:00Z
END_MS = 1672531199999     # 2022-12-31T23:59:59Z
STEP_MS = 86400000

# (输出文件名, 镜像交易对, 名次) —— 币安全年可用
MIRROR = [
    ("BTCUSDT", "BTCUSDT", 1), ("ETHUSDT", "ETHUSDT", 2),
    ("BNBUSDT", "BNBUSDT", 5), ("XRPUSDT", "XRPUSDT", 6),
    ("DOGEUSDT", "DOGEUSDT", 8), ("ADAUSDT", "ADAUSDT", 9),
    ("MATICUSDT", "MATICUSDT", 10), ("LTCUSDT", "LTCUSDT", 12),
    ("TRXUSDT", "TRXUSDT", 13), ("DOTUSDT", "DOTUSDT", 14),
    ("SOLUSDT", "SOLUSDT", 15), ("SHIBUSDT", "SHIBUSDT", 16),
    ("AVAXUSDT", "AVAXUSDT", 18), ("UNIUSDT", "UNIUSDT", 19),
    ("XMRUSDT", "XMRUSDT", 21), ("ATOMUSDT", "ATOMUSDT", 22),
    ("LINKUSDT", "LINKUSDT", 23), ("XLMUSDT", "XLMUSDT", 24),
    ("ETCUSDT", "ETCUSDT", 25), ("BCHUSDT", "BCHUSDT", 26),
    ("QNTUSDT", "QNTUSDT", 29), ("ALGOUSDT", "ALGOUSDT", 30),
]

# (输出文件名, Gate.io 交易对, 名次) —— 币安无此币种
GATE_PAIRS = [("LEOUSDT", "LEO_USDT", 20), ("CROUSDT", "CRO_USDT", 27),
              ("OKBUSDT", "OKB_USDT", 28)]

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


def fetch_mirror(symbol: str) -> list:
    """币安镜像取 2022 全年日线（一页即可）。"""
    rows = fetch_page(symbol, START_MS)
    return [r for r in rows if START_MS <= r[0] <= END_MS]


def fetch_gate(pair: str) -> list:
    """Gate.io 日线（200 天分块），返回 7 字段行 [t, o, h, l, c, v, close_t]。"""
    rows, cur = [], START_MS // 1000
    while cur <= END_MS // 1000:
        url = (f"{GATE_BASE}/api/v4/spot/candlesticks?currency_pair={pair}"
               f"&interval=1d&from={cur}&to={cur + 200 * 86400 - 1}")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=20) as resp:
                    raw = json.loads(resp.read().decode())
                if not isinstance(raw, list):
                    raise ValueError(f"非列表响应: {str(raw)[:100]}")
                for r in raw:
                    t = int(r[0]) * 1000
                    # Gate 行: [t, quote_vol, close, high, low, open, base_vol]
                    rows.append([t, r[5], r[3], r[4], r[2], r[6], t + STEP_MS - 1])
                break
            except Exception as e:
                if attempt == 2:
                    raise
                print(f"  [重试] {e}")
                time.sleep(2 * (attempt + 1))
        cur += 200 * 86400
        time.sleep(0.2)
    rows.sort(key=lambda r: r[0])
    return [r for r in rows if START_MS <= r[0] <= END_MS]


def write_csv(path: str, rows: list):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for r in rows:
            w.writerow([r[0], fmt_time(r[0]), r[1], r[2], r[3], r[4], r[5],
                        fmt_time(r[6])])


def main():
    out_dir = os.path.join("data", "top30_2022")
    os.makedirs(out_dir, exist_ok=True)
    print(f"2022-01-01 ~ 2022-12-31，共 {len(MIRROR) + len(GATE_PAIRS)} 个币种")

    for name, sym, rank in MIRROR:
        sys.stdout.write(f"[{rank:>2}] {name:<12} {sym} ")
        sys.stdout.flush()
        try:
            rows = fetch_mirror(sym)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
            print(f"{len(rows):>4} 根  {fmt_time(rows[0][0]) if rows else '-'}")
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)

    for name, pair, rank in GATE_PAIRS:
        sys.stdout.write(f"[{rank:>2}] {name:<12} Gate:{pair} ")
        sys.stdout.flush()
        try:
            rows = fetch_gate(pair)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
            print(f"{len(rows):>4} 根  {fmt_time(rows[0][0]) if rows else '-'}")
        except Exception as e:
            print(f"失败: {e}")


if __name__ == "__main__":
    main()
