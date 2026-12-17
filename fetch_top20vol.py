#!/usr/bin/env python3
"""拉取指定月份币安现货 USDT 对交易量前 20 币种的日线数据（月度参数化版）

口径：币安现货全部 TRADING 状态的 USDT 交易对，按该月月度 K 线 quote_volume
排序；剔除稳定币/法币/杠杆代币；取前 20。
日线自该月前 2 个月起拉（供 EMA20 预热），写 data/top20vol_YYYYMM/<SYM>_1d.csv；
排名与月交易量存同目录 ranking_YYYYMM.csv。

用法: python3 fetch_top20vol.py --month 2023-03
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

REST_BASE = "https://data-api.binance.vision"

# 剔除：稳定币/法币（真实币种不排名它们）
STABLES = {"USDC", "BUSD", "TUSD", "USDP", "DAI", "FDUSD", "USDS", "USDD",
           "USTC", "USDE", "EUR", "GBP", "TRY", "EURT", "AEUR", "GUSD",
           "PAX", "USDT"}

# 2023 年后已退市/更名、今天的 exchangeInfo 里不存在的符号（镜像仍可查历史）：
# MATIC 2024 年更名 POL，2023 年各月交易量均在前 5（$3~4B/月）；其余退市币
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


def month_volume(symbol: str, month_start_ms: int) -> float:
    """该月月度 K 线 quote volume（失败或当月无数据返回 -1）。"""
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval=1M"
           f"&startTime={month_start_ms}&limit=1")
    try:
        rows = http_json(url)
        if rows and rows[0][0] == month_start_ms:
            return float(rows[0][7])
    except Exception:
        pass
    return -1.0


def main():
    ap = argparse.ArgumentParser(description="币安现货月度交易量前 20 拉取")
    ap.add_argument("--month", required=True, help="YYYY-MM，如 2023-03")
    ap.add_argument("--interval", default="1d",
                    choices=["1d", "4h", "1h", "15m", "5m"],
                    help="K 线周期（默认 1d）")
    args = ap.parse_args()
    y, m = map(int, args.month.split("-"))
    tag = f"{y:04d}{m:02d}"
    iv = args.interval
    iv_ms = (300000 if iv == "5m" else 900000 if iv == "15m"
             else 3600000 if iv == "1h" else 14400000 if iv == "4h"
             else 86400000)
    time_fmt = "%Y-%m-%d %H:%M" if iv != "1d" else "%Y-%m-%d"
    DATA_DIR = os.path.join("data", f"top20vol_{tag}" + ("" if iv == "1d"
                            else f"_{iv}"))
    os.makedirs(DATA_DIR, exist_ok=True)

    month_start = datetime(y, m, 1, tzinfo=timezone.utc)
    if m == 12:
        month_end = datetime(y + 1, 1, 1, tzinfo=timezone.utc)
    else:
        month_end = datetime(y, m + 1, 1, tzinfo=timezone.utc)
    month_start_ms = int(month_start.timestamp() * 1000)
    month_end_ms = int(month_end.timestamp() * 1000) - 1
    # EMA20 预热：前 2 个月
    warm_start = datetime(y, m, 1, tzinfo=timezone.utc)
    if m <= 2:
        warm_start = datetime(y - 1, m + 10, 1, tzinfo=timezone.utc)
    else:
        warm_start = datetime(y, m - 2, 1, tzinfo=timezone.utc)
    daily_start_ms = int(warm_start.timestamp() * 1000)

    # 1) 全量 USDT 现货交易对（今天的 exchangeInfo + 退市补录）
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
    print(f"候选 USDT 对：{len(symbols)} 个（含退市补录 {len(EXTRA_SYMBOLS)}），"
          f"拉取 {args.month} 月度交易量...")

    # 2) 并发拉月度交易量；失败符号再顺序重试一遍（防瞬时网络失败漏排名）
    with ThreadPoolExecutor(max_workers=6) as ex:
        vols = list(ex.map(lambda s: month_volume(s, month_start_ms), symbols))
    failed = [sym for sym, v in zip(symbols, vols) if v < 0]
    if failed:
        print(f"第一遍 {len(failed)} 个符号失败，顺序重试...")
        retry = {}
        for i, sym in enumerate(failed):
            v = month_volume(sym, month_start_ms)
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

    # 3) K 线（前 2 个月起，含 EMA20 预热段；>1000 根时按 limit=1000 分页），
    #    4 并发下载后写 CSV
    def download(sym: str):
        rows, cur = [], daily_start_ms
        while cur <= month_end_ms:
            url = (f"{REST_BASE}/api/v3/klines?symbol={sym}&interval={iv}"
                   f"&startTime={cur}&limit=1000")
            part = http_json(url)
            rows.extend(part)
            if len(part) < 1000:
                break
            cur = part[-1][0] + iv_ms
        return sym, [r for r in rows
                     if daily_start_ms <= r[0] <= month_end_ms]
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda t: download(t[0]), top20))
    min_rows = (24000 if iv == "5m" else 7000 if iv == "15m"
                else 1500 if iv == "1h" else 500 if iv == "4h" else 40)
    for sym, rows in results:
        if len(rows) < min_rows:      # 预热不足
            print(f"  {sym}: 仅 {len(rows)} 根（预热不足）")
        path = os.path.join(DATA_DIR, f"{sym}_{iv}.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["open_time_ms", "open_time", "open", "high", "low",
                        "close", "volume", "close_time"])
            for r in rows:
                w.writerow([r[0], datetime.fromtimestamp(r[0] / 1000,
                            timezone.utc).strftime(time_fmt),
                            float(r[1]), float(r[2]), float(r[3]), float(r[4]),
                            float(r[5]), datetime.fromtimestamp((r[0] + iv_ms
                            - 1) / 1000, timezone.utc).strftime(time_fmt)])

    with open(os.path.join(DATA_DIR, f"ranking_{tag}.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "quote_volume"])
        for sym, vol in top20:
            w.writerow([sym, f"{vol:.0f}"])
    print(f"完成：{len(top20)} 币 {iv} K 线 + ranking_{tag}.csv → {DATA_DIR}")


if __name__ == "__main__":
    main()
