#!/usr/bin/env python3
"""形态稳健性检验（pattern_stats.py 的后续分析，复用其形态定义与统计函数）

针对 README「研究进展记录」中已确认发现做的四项验证：
  split  分半检验：2024 vs 2025-2026，看形态优势是否跨时间稳定
  short  做空镜像：形态 A/B 的做空版本 + fade 做多信号（重点 ETH 吞没回调）
  vol    量能过滤：信号 K 线量 > 20 均量，是否提升做多形态表现
  pool   三品种合并：同一形态跨品种 pooling，提升统计功效

用法:
  python3 pattern_robustness.py            # 全部检验，默认 data/um_*.csv（1h+4h）
  python3 pattern_robustness.py -t split short
  python3 pattern_robustness.py data/um_BTCUSDT_1h.csv
"""

import argparse
import glob
import os
import statistics
from datetime import datetime, timezone

from pattern_stats import (HORIZONS, EMA_FAST, EMA_SLOW, PIN_LOOKBACK,
                           load_klines, ema_series, forward_returns, PATTERNS)

SPLIT_TS = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
VOL_SMA = 20


# ---------------------------------------------------------------- 做空镜像形态
def detect_engulf_pullback_short(bars, i, ema_fast, ema_slow) -> bool:
    """A') 下降趋势反弹看跌吞没（形态 A 镜像）：
    收盘在 EMA50 下方且 EMA20 < EMA50；最高价反弹触及 EMA20；
    前一根阳线，信号 K 线阴线且实体包住前一根实体。"""
    if i < 1 or ema_fast[i] is None or ema_slow[i] is None:
        return False
    cur, prev = bars[i], bars[i - 1]
    trend_dn = cur["c"] < ema_slow[i] and ema_fast[i] < ema_slow[i]
    pullback = cur["h"] >= ema_fast[i]
    engulf = (prev["c"] > prev["o"] and cur["c"] < cur["o"]
              and cur["c"] <= prev["o"] and cur["o"] >= prev["c"])
    return trend_dn and pullback and engulf


def detect_pin_at_high_short(bars, i, *_args) -> bool:
    """B') 高位 pin bar（看空，形态 B 镜像）：
    最高价 = 近 PIN_LOOKBACK 根最高；上影线 >= 2 倍实体；收盘在区间下半部。"""
    if i < PIN_LOOKBACK - 1:
        return False
    cur = bars[i]
    if cur["h"] != max(b["h"] for b in bars[i - PIN_LOOKBACK + 1:i + 1]):
        return False
    body = abs(cur["c"] - cur["o"])
    upper_wick = cur["h"] - max(cur["o"], cur["c"])
    rng = cur["h"] - cur["l"]
    if rng == 0:
        return False
    return upper_wick >= 2 * body and (cur["h"] - cur["c"]) >= 0.5 * rng


SHORT_PATTERNS = {
    "engulf_pullback": detect_engulf_pullback_short,
    "pin_at_low": detect_pin_at_high_short,   # 输出名与做多版对应，便于对比
}


# ---------------------------------------------------------------- 公共工具
def fmt(rs) -> str:
    """一组收益的紧凑统计串。"""
    if not rs:
        return "n=0"
    win = sum(1 for x in rs if x > 0) / len(rs) * 100
    return (f"n={len(rs):<4} 胜率{win:5.1f}% 均值{statistics.mean(rs):+.3f}% "
            f"中位{statistics.median(rs):+.3f}%")


def collect(bars, detector, direction=+1, cond=None):
    """对满足 cond(i) 且触发 detector 的 K 线收集前向收益。
    direction=-1 时收益取负（做空视角）。返回 {horizon: [rets]}。"""
    closes = [b["c"] for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW)
    rets = {n: [] for n in HORIZONS}
    for i in range(len(bars)):
        if cond and not cond(i):
            continue
        if not detector(bars, i, ema_fast, ema_slow):
            continue
        fr = forward_returns(bars, i)
        if fr:
            for n in HORIZONS:
                rets[n].append(direction * fr[n])
    return rets


def baseline(bars, cond=None):
    rets = {n: [] for n in HORIZONS}
    for i in range(len(bars)):
        if cond and not cond(i):
            continue
        fr = forward_returns(bars, i)
        if fr:
            for n in HORIZONS:
                rets[n].append(fr[n])
    return rets


# ---------------------------------------------------------------- 检验 1：分半
def check_split(paths):
    print("\n" + "=" * 100)
    print("检验 1  分半检验（信号时间 2024 vs 2025-2026，做多）")
    print("=" * 100)
    for path in paths:
        bars = load_klines(path)
        print(f"\n=== {os.path.basename(path)} ===")
        halves = [("2024  ", lambda i: bars[i]["t"] < SPLIT_TS),
                  ("2025+ ", lambda i: bars[i]["t"] >= SPLIT_TS)]
        for pname, detector in PATTERNS.items():
            print(f"  [{pname}]")
            for n in HORIZONS:
                cells = []
                for label, cond in halves:
                    rets = collect(bars, detector, cond=cond)
                    cells.append(f"{label} {fmt(rets[n])}")
                print(f"    {n:>2}根 | " + " || ".join(cells))
        for label, cond in halves:
            print(f"  baseline {label}: " +
                  " | ".join(f"{n}根 {fmt(baseline(bars, cond)[n])}" for n in HORIZONS))


# ---------------------------------------------------------------- 检验 2：做空
def check_short(paths):
    print("\n" + "=" * 100)
    print("检验 2  做空镜像形态 + fade 做多信号（收益均为做空视角）")
    print("=" * 100)
    for path in paths:
        bars = load_klines(path)
        print(f"\n=== {os.path.basename(path)} ===")
        for pname, detector in SHORT_PATTERNS.items():
            rets = collect(bars, detector, direction=-1)
            print(f"  short_{pname:<13}: " +
                  " | ".join(f"{n}根 {fmt(rets[n])}" for n in HORIZONS))
        for pname, detector in PATTERNS.items():
            rets = collect(bars, detector, direction=-1)
            print(f"  fade_long_{pname:<8}: " +
                  " | ".join(f"{n}根 {fmt(rets[n])}" for n in HORIZONS))
        base = baseline(bars)
        neg = {n: [-x for x in base[n]] for n in HORIZONS}
        print(f"  baseline(做空)     : " +
              " | ".join(f"{n}根 {fmt(neg[n])}" for n in HORIZONS))


# ---------------------------------------------------------------- 检验 3：量能过滤
def check_vol(paths):
    print("\n" + "=" * 100)
    print(f"检验 3  量能过滤（信号 K 线量 > {VOL_SMA} 根均量，做多形态）")
    print("=" * 100)
    for path in paths:
        bars = load_klines(path)
        # 严格 SMA20 均量序列
        vol_sma = [None] * len(bars)
        for i in range(VOL_SMA - 1, len(bars)):
            vol_sma[i] = sum(b["v"] for b in bars[i - VOL_SMA + 1:i + 1]) / VOL_SMA
        hi_vol = lambda i: vol_sma[i] is not None and bars[i]["v"] > vol_sma[i]
        lo_vol = lambda i: vol_sma[i] is not None and bars[i]["v"] <= vol_sma[i]
        print(f"\n=== {os.path.basename(path)} ===")
        for pname, detector in PATTERNS.items():
            print(f"  [{pname}]")
            for n in HORIZONS:
                all_r = collect(bars, detector)[n]
                hi_r = collect(bars, detector, cond=hi_vol)[n]
                lo_r = collect(bars, detector, cond=lo_vol)[n]
                print(f"    {n:>2}根 | 全部 {fmt(all_r)} || 放量 {fmt(hi_r)} || 缩量 {fmt(lo_r)}")


# ---------------------------------------------------------------- 检验 4：合并样本
def check_pool(paths):
    print("\n" + "=" * 100)
    print("检验 4  三品种合并样本（按周期分组 pooling，做多）")
    print("=" * 100)
    by_interval = {}
    for path in paths:
        interval = os.path.basename(path).rsplit("_", 1)[-1].replace(".csv", "")
        by_interval.setdefault(interval, []).append(path)
    for interval in sorted(by_interval):
        group = by_interval[interval]
        print(f"\n=== {interval} 合并 ({', '.join(os.path.basename(p) for p in group)}) ===")
        for pname, detector in PATTERNS.items():
            pooled = {n: [] for n in HORIZONS}
            for path in group:
                rets = collect(load_klines(path), detector)
                for n in HORIZONS:
                    pooled[n].extend(rets[n])
            print(f"  {pname:<16}: " +
                  " | ".join(f"{n}根 {fmt(pooled[n])}" for n in HORIZONS))
        base = {n: [] for n in HORIZONS}
        for path in group:
            br = baseline(load_klines(path))
            for n in HORIZONS:
                base[n].extend(br[n])
        print(f"  {'baseline':<16}: " +
              " | ".join(f"{n}根 {fmt(base[n])}" for n in HORIZONS))


CHECKS = {"split": check_split, "short": check_short,
          "vol": check_vol, "pool": check_pool}


def main():
    p = argparse.ArgumentParser(description="形态稳健性检验（分半/做空/量能/合并）")
    p.add_argument("csv", nargs="*", default=None,
                   help="CSV 路径，默认 data/um_*.csv")
    p.add_argument("-t", "--tests", nargs="+", choices=CHECKS.keys(),
                   default=list(CHECKS.keys()), help="要跑的检验，默认全部")
    args = p.parse_args()
    paths = args.csv or sorted(glob.glob(os.path.join("data", "um_*.csv")))
    if not paths:
        print("没有找到数据文件，先运行 download_um_klines.py")
        return
    for name in args.tests:
        CHECKS[name](paths)


if __name__ == "__main__":
    main()
