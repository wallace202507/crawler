#!/usr/bin/env python3
"""拉取 2023-02 币安现货 USDT 对交易量前 20 币种的日线数据

口径：币安现货全部 TRADING 状态的 USDT 交易对，按 2023-02 月度 K 线
quote_volume 排序；剔除稳定币/法币/杠杆代币；取前 20。
日线自 2022-12-01 起拉（供 EMA20 预热），写 data/top20vol_202302/<SYM>_1d.csv；
排名与月交易量存 data/top20vol_202302/ranking_202302.csv。

用法: python3 fetch_top20vol_202302.py
"""

import csv
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

REST_BASE = "https://data-api.binance.vision"
DATA_DIR = os.path.join("data", "top20vol_202302")

MONTH_START_MS = 1675209600000    # 2023-02-01T00:00:00Z
MONTH_END_MS = 1677628799999      # 2023-02-28T23:59:59Z
DAILY_START_MS = 1669852800000    # 2022-12-01（EMA20 预热）

# 剔除：稳定币/法币（真实币种不排名它们）
STABLES = {"USDC", "BUSD", "TUSD", "USDP", "DAI", "FDUSD", "USDS", "USDD",
           "USTC", "USDE", "EUR", "GBP", "TRY", "EURT", "AEUR", "GUSD",
           "PAX", "USDT"}

# 2023 年后已退市/更名、今天的 exchangeInfo 里不存在的符号（镜像仍可查历史）：
# MATIC 2024 年更名为 POL，2023-02 交易量 $3.83B 应排第 3；其余退市币
# （WAVES/OMG/BTS/TOMO/DENT/XEC/KSM/FLOW 等）实测远低于前 20 门槛，不列入
EXTRA_SYMBOLS = ["MATICUSDT"]


def http_json(url: str, timeout: int = 30):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def month_volume(symbol: str) -> float:
    """2023-02 月度 K 线 quote volume（失败返回 -1）。"""
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval=1M"
           f"&startTime={MONTH_START_MS}&limit=1")
    try:
        rows = http_json(url)
        if rows and rows[0][0] == MONTH_START_MS:
            return float(rows[0][7])
    except Exception:
        pass
    return -1.0


def main():
    os.makedirs(DATA_DIR, exist_ok=True)

    # 1) 全量 USDT 现货交易对
    info = http_json(f"{REST_BASE}/api/v3/exchangeInfo")
    symbols = []
    for s in info["symbols"]:
        if (s["status"] == "TRADING" and s["quoteAsset"] == "USDT"
                and s.get("isSpotTradingAllowed", True)):
            base = s["baseAsset"]
            if base in STABLES:
                continue
            if base.endswith(("UP", "DOWN", "BULL", "BEAR")):
                continue
            symbols.append(s["symbol"])
    for sym in EXTRA_SYMBOLS:
        if sym not in symbols:
            symbols.append(sym)
    print(f"候选 USDT 对：{len(symbols)} 个（含退市补录 {len(EXTRA_SYMBOLS)}），拉取 2023-02 月度交易量...")

    # 2) 并发拉月度交易量；失败/空结果符号再顺序重试一遍（防瞬时网络失败漏排名）
    with ThreadPoolExecutor(max_workers=6) as ex:
        vols = list(ex.map(month_volume, symbols))
    failed = [sym for sym, v in zip(symbols, vols) if v < 0]
    if failed:
        print(f"第一遍 {len(failed)} 个符号失败，顺序重试...")
        retry = {}
        for i, sym in enumerate(failed):
            v = month_volume(sym)
            if v > 0:
                retry[sym] = v
            if (i + 1) % 50 == 0:
                print(f"  重试 {i + 1}/{len(failed)}，已补回 {len(retry)}")
        vols = [retry.get(sym, v) for sym, v in zip(symbols, vols)]
        print(f"重试补回 {len(retry)} 个符号")
    ranking = [(sym, v) for sym, v in zip(symbols, vols) if v > 0]
    ranking.sort(key=lambda t: -t[1])
    top20 = ranking[:20]
    print(f"有效 {len(ranking)} 对，前 20：")
    for i, (sym, v) in enumerate(top20, 1):
        print(f"  {i:>2}. {sym:<12} ${v / 1e9:,.3f}B")

    # 3) 日线（2022-12-01 起，含 EMA20 预热段），写 CSV
    for sym, vol in top20:
        url = (f"{REST_BASE}/api/v3/klines?symbol={sym}&interval=1d"
               f"&startTime={DAILY_START_MS}&limit=100")
        rows = http_json(url)
        rows = [r for r in rows if DAILY_START_MS <= r[0] <= MONTH_END_MS]
        if len(rows) < 40:      # 2022-12 起的币种不足预热 → 记录提示
            print(f"  {sym}: 仅 {len(rows)} 根（预热不足）")
        path = os.path.join(DATA_DIR, f"{sym}_1d.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["open_time_ms", "open_time", "open", "high", "low",
                        "close", "volume", "close_time"])
            for r in rows:
                w.writerow([r[0], datetime.fromtimestamp(r[0] / 1000, timezone.utc)
                            .strftime("%Y-%m-%d"),
                            float(r[1]), float(r[2]), float(r[3]), float(r[4]),
                            float(r[5]), datetime.fromtimestamp(r[6] / 1000,
                            timezone.utc).strftime("%Y-%m-%d")])

    with open(os.path.join(DATA_DIR, "ranking_202302.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "quote_volume"])
        for sym, vol in top20:
            w.writerow([sym, f"{vol:.0f}"])
    print(f"完成：{len(top20)} 币日线 + ranking_202302.csv → {DATA_DIR}")


if __name__ == "__main__":
    main()
