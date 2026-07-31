#!/usr/bin/env python3
"""价格行为形态统计：给定品种 K 线 CSV，统计形态出现后 N 根 K 线的表现

统计两个经典做多形态（规则见各 detector 函数注释）：
  A) 上升趋势回调吞没  —— 趋势中价格回踩 EMA20 附近出现看涨吞没
  B) 区间低位 pin bar —— 创 20 根新低、长下影、收盘在上半部

输出: 样本数、胜率、平均/中位收益，并与全样本基准（任意 K 线的前向收益）对比。
收益均从信号 K 线收盘价起算，去掉末尾不足 N 根的信号。

用法:
  python3 pattern_stats.py                          # 统计 data/ 下全部 um_*_1h.csv
  python3 pattern_stats.py data/um_BTCUSDT_1h.csv
"""

import argparse
import csv
import glob
import os
import statistics

HORIZONS = (5, 10, 20)
EMA_FAST, EMA_SLOW = 20, 50
PIN_LOOKBACK = 20


def load_klines(csv_path: str) -> list:
    """读 CSV -> list of dict(t,o,h,l,c,v,tbv,rsi)，数值型，按时间升序。
    tbv = taker_buy_volume（主动买量），rsi = rsi14（前 14 行为 None），旧格式缺列为 0/None。"""
    out = []
    with open(csv_path, "r", newline="") as f:
        for r in csv.reader(f):
            if r and r[0].isdigit():
                out.append({"t": int(r[0]), "o": float(r[2]), "h": float(r[3]),
                            "l": float(r[4]), "c": float(r[5]), "v": float(r[6]),
                            "tbv": float(r[11]) if len(r) > 11 and r[11] else 0.0,
                            "rsi": float(r[12]) if len(r) > 12 and r[12] else None})
    return out


def ema_series(values: list, period: int) -> list:
    """EMA，前 period-1 个为 None，第 period-1 个用 SMA 起算。"""
    out = [None] * len(values)
    if len(values) < period:
        return out
    sma = sum(values[:period]) / period
    out[period - 1] = sma
    k = 2 / (period + 1)
    for i in range(period, len(values)):
        out[i] = values[i] * k + out[i - 1] * (1 - k)
    return out


# ---------------------------------------------------------------- 形态定义
def detect_engulf_pullback(bars, i, ema_fast, ema_slow) -> bool:
    """A) 上升趋势回调看涨吞没：
    - 趋势：收盘在 EMA50 上方且 EMA20 > EMA50
    - 回调：信号 K 线最低价触及/跌破 EMA20（回踩快线）
    - 吞没：前一根阴线，信号 K 线阳线且实体包住前一根实体"""
    if i < 1 or ema_fast[i] is None or ema_slow[i] is None:
        return False
    cur, prev = bars[i], bars[i - 1]
    trend_up = cur["c"] > ema_slow[i] and ema_fast[i] > ema_slow[i]
    pullback = cur["l"] <= ema_fast[i]
    engulf = (prev["c"] < prev["o"] and cur["c"] > cur["o"]
              and cur["c"] >= prev["o"] and cur["o"] <= prev["c"])
    return trend_up and pullback and engulf


def detect_pin_at_low(bars, i, *_args) -> bool:
    """B) 低位 pin bar（看多）：
    - 信号 K 线最低价 = 近 PIN_LOOKBACK 根最低（含自身）
    - 下影线 >= 2 倍实体
    - 收盘价位于该 K 线区间上半部"""
    if i < PIN_LOOKBACK - 1:
        return False
    cur = bars[i]
    if cur["l"] != min(b["l"] for b in bars[i - PIN_LOOKBACK + 1:i + 1]):
        return False
    body = abs(cur["c"] - cur["o"])
    lower_wick = min(cur["o"], cur["c"]) - cur["l"]
    rng = cur["h"] - cur["l"]
    if rng == 0:
        return False
    return lower_wick >= 2 * body and (cur["c"] - cur["l"]) >= 0.5 * rng


PATTERNS = {
    "engulf_pullback": detect_engulf_pullback,
    "pin_at_low": detect_pin_at_low,
}


# ---------------------------------------------------------------- 统计
def forward_returns(bars, idx, horizons=HORIZONS):
    """信号 K 线收盘价到其后第 N 根收盘价的收益率；数据不足返回 None。"""
    base = bars[idx]["c"]
    out = {}
    for n in horizons:
        if idx + n < len(bars):
            out[n] = (bars[idx + n]["c"] - base) / base * 100
    return out if len(out) == len(horizons) else None


def summarize(name, rets_by_h):
    print(f"  {name:<16}", end="")
    for n in HORIZONS:
        rs = rets_by_h[n]
        if not rs:
            print(f" | {n}根: 无样本          ", end="")
            continue
        win = sum(1 for x in rs if x > 0) / len(rs) * 100
        print(f" | {n}根: n={len(rs):<4} 胜率{win:5.1f}% "
              f"均值{statistics.mean(rs):+.3f}% 中位{statistics.median(rs):+.3f}%", end="")
    print()


def analyze(csv_path: str):
    bars = load_klines(csv_path)
    closes = [b["c"] for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW)
    print(f"\n=== {os.path.basename(csv_path)}  ({len(bars)} 根) ===")

    for pname, detector in PATTERNS.items():
        rets = {n: [] for n in HORIZONS}
        for i in range(len(bars)):
            if not detector(bars, i, ema_fast, ema_slow):
                continue
            fr = forward_returns(bars, i)
            if fr:
                for n in HORIZONS:
                    rets[n].append(fr[n])
        summarize(pname, rets)

    # 基准：所有可计算前向收益的 K 线
    base = {n: [] for n in HORIZONS}
    for i in range(len(bars)):
        fr = forward_returns(bars, i)
        if fr:
            for n in HORIZONS:
                base[n].append(fr[n])
    summarize("baseline(全部K线)", base)


def main():
    p = argparse.ArgumentParser(description="价格行为形态前向收益统计")
    p.add_argument("csv", nargs="*", default=None,
                   help="CSV 路径，默认统计 data/um_*_1h.csv")
    args = p.parse_args()
    paths = args.csv or sorted(glob.glob(os.path.join("data", "um_*_1h.csv")))
    if not paths:
        print("没有找到数据文件，先运行 download_um_klines.py")
        return
    for path in paths:
        analyze(path)


if __name__ == "__main__":
    main()
