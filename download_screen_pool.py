#!/usr/bin/env python3
"""筛查库验证用数据下载：把筛查 CSV 中通过品种的 4h 月度归档下载到本地

通过条件与 screen_um_perps.py 一致：费后均值>0 且 跑赢自身基准 且 PF>1.05。
数据窗口 2024-01 起至当月，落盘 data/screen4h/<SYM>_4h.csv（与主力品种目录分开，
避免 pattern_robustness.py 默认 glob 混入）。已存在的 CSV 跳过，可断点续传。

用法:
  python3 download_screen_pool.py                     # 默认读 data/screen_um_perps_20260730.csv
  python3 download_screen_pool.py --workers 8
"""

import argparse
import csv
import os
from datetime import date

from screen_um_perps import download_symbol, month_stamps

HEADER = ["open_time_ms", "open_time", "open", "high", "low", "close", "volume",
          "close_time_ms", "close_time", "quote_volume", "trades",
          "taker_buy_volume", "rsi14", "obv"]  # 与 pattern_stats.load_klines 兼容


def passed_symbols(screen_csv: str) -> list:
    """筛查 CSV 中满足通过条件的独立品种（304 行 -> ~265 个）。"""
    out = set()
    with open(screen_csv, newline="") as f:
        for r in csv.DictReader(f):
            net, base, pf = float(r["net_mean"]), float(r["base_net"]), float(r["pf"])
            if net > 0 and net > base and pf > 1.05:
                out.add(r["symbol"])
    return sorted(out)


def main():
    p = argparse.ArgumentParser(description="下载筛查库通过品种的 4h 月度归档")
    p.add_argument("screen_csv", nargs="?", default="data/screen_um_perps_20260730.csv")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--start", default="2024-01")
    args = p.parse_args()

    syms = passed_symbols(args.screen_csv)
    y, m = args.start.split("-")
    stamps = list(month_stamps(date(int(y), int(m), 1), date.today()))
    today = date.today()
    stamps.append(f"{today.year:04d}-{today.month:02d}")  # 含当月（归档逐日更新）
    print(f"通过品种 {len(syms)} 个，月份 {stamps[0]} ~ {stamps[-1]} "
          f"（{len(stamps)} 个月），workers={args.workers}", flush=True)

    os.makedirs(os.path.join("data", "screen4h"), exist_ok=True)
    done = skip = 0
    for k, sym in enumerate(syms, 1):
        out = os.path.join("data", "screen4h", f"{sym}_4h.csv")
        if os.path.exists(out):
            skip += 1
            continue
        bars = download_symbol(sym, "4h", stamps, args.workers)
        with open(out, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            for b in bars:
                w.writerow([b["t"], "", b["o"], b["h"], b["l"], b["c"], b["v"],
                            "", "", "", "", "", "", ""])
        done += 1
        if k % 10 == 0 or k == len(syms):
            print(f"  进度 {k}/{len(syms)}  新下载 {done}  跳过 {skip}", flush=True)
    print(f"完成: 新下载 {done}，已存在跳过 {skip}")


if __name__ == "__main__":
    main()
