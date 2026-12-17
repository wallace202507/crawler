#!/usr/bin/env python3
"""拉取 2023-01 市值前 20 币种（2022-12-31 榜）的 1 小时 K 线

口径：2022-12-31 市值前 20，剔除稳定币（USDT/USDC/BUSD/DAI 等）。
1h 自 2022-12-28 起拉（EMA20 预热 3 天 = 72 根），写
data/top20mc_202301_1h/<SYM>_1h.csv；排名存同目录 ranking.csv。

用法: python3 fetch_top20mc_202301_1h.py
"""

import csv
import json
import os
import time
import urllib.request
from datetime import datetime, timezone

REST_BASE = "https://data-api.binance.vision"
GATE_BASE = "https://api.gateio.ws"
DATA_DIR = os.path.join("data", "top20mc_202301_1h")

START_MS = 1672185600000     # 2022-12-28T00:00:00Z（预热 3 天）
END_MS = 1675209599999       # 2023-01-31T23:59:59Z

# LEO 1h 数据全源不可得（币安镜像 400、期货当时未上市、Gate 仅 4h+、
# OKX/Bitfinex 本机不可达）→ 以市值榜第 26 名 BCH 顺延补入（图上注明）
GATE_FALLBACK = {}

# 2022-12-31 市值前 20（稳定币名次 3/4/7/11/17 剔除后顺延；
# LEO(20) 1h 数据不可得，以 BCH(26) 顺延补入）
RANKS = [
    ("BTCUSDT", 1), ("ETHUSDT", 2), ("BNBUSDT", 5), ("XRPUSDT", 6),
    ("DOGEUSDT", 8), ("ADAUSDT", 9), ("MATICUSDT", 10), ("LTCUSDT", 12),
    ("TRXUSDT", 13), ("DOTUSDT", 14), ("SOLUSDT", 15), ("SHIBUSDT", 16),
    ("AVAXUSDT", 18), ("UNIUSDT", 19), ("XMRUSDT", 21),
    ("ATOMUSDT", 22), ("LINKUSDT", 23), ("XLMUSDT", 24), ("ETCUSDT", 25),
    ("BCHUSDT", 26),
]


def http_json(url: str):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def gate_1h(pair: str) -> list:
    """Gate.io 1h，返回币安格式行 [t, o, h, l, c, v, close_t]（毫秒）。"""
    url = (f"{GATE_BASE}/api/v4/spot/candlesticks?currency_pair={pair}"
           f"&interval=1h&from={START_MS // 1000}&to={END_MS // 1000}&limit=1000")
    raw = http_json(url)
    if not isinstance(raw, list):
        raise ValueError(f"非列表响应: {str(raw)[:100]}")
    rows = []
    for r in raw:
        t = int(r[0]) * 1000
        # Gate 行: [t, quote_vol, close, high, low, open, base_vol]
        rows.append([t, r[5], r[3], r[4], r[2], r[6], t + 3599999])
    rows.sort(key=lambda r: r[0])
    return [r for r in rows if START_MS <= r[0] <= END_MS]


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    ok = []
    for name, rank in RANKS:
        rows = None
        if name in GATE_FALLBACK:
            try:
                rows = gate_1h(GATE_FALLBACK[name])
            except Exception as e:
                print(f"[{rank:>2}] {name}: Gate 请求失败 {e}")
                continue
        else:
            url = (f"{REST_BASE}/api/v3/klines?symbol={name}&interval=1h"
                   f"&startTime={START_MS}&limit=1000")
            try:
                rows = http_json(url)
            except Exception as e:
                print(f"[{rank:>2}] {name}: 请求失败 {e}")
                continue
            rows = [r for r in rows if START_MS <= r[0] <= END_MS]
        if len(rows) < 800:
            print(f"[{rank:>2}] {name}: 仅 {len(rows)} 根，跳过")
            continue
        path = os.path.join(DATA_DIR, f"{name}_1h.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["open_time_ms", "open_time", "open", "high", "low",
                        "close", "volume", "close_time"])
            for r in rows:
                w.writerow([r[0], datetime.fromtimestamp(r[0] / 1000,
                            timezone.utc).strftime("%Y-%m-%d %H:%M"),
                            float(r[1]), float(r[2]), float(r[3]), float(r[4]),
                            float(r[5]), datetime.fromtimestamp(r[6] / 1000,
                            timezone.utc).strftime("%Y-%m-%d %H:%M")])
        ok.append((name, rank))
        print(f"[{rank:>2}] {name:<12} {len(rows)} 根 ok")

    with open(os.path.join(DATA_DIR, "ranking.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "rank"])
        for name, rank in ok:
            w.writerow([name, rank])
    print(f"完成：{len(ok)}/{len(RANKS)} 币 → {DATA_DIR}")


if __name__ == "__main__":
    main()
