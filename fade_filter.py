#!/usr/bin/env python3
"""ETH fade 吞没状态过滤器：找出区分 2024-2025 有效 / 2026 失效的区分变量

背景（README 第三轮）：ETH 4h fade 吞没（做空看涨吞没回调信号）5 根均值-基准差值
2024 +0.580 / 2025 +0.683 / 2026 -1.348 —— fade 依赖市场状态。
本脚本在信号时点计算候选状态变量（趋势/波动率/量能/BTC 环境），检验哪个变量
能把「fade 有效」与「fade 失效」的市场状态分开。

口径与 pattern_robustness.check_yearly 一致：fade = 对做多吞没信号取负（做空视角），
持有 5 根，收益从信号收盘起算，未计手续费；基准 = 同年全部 K 线的 5 根前向收益取负。

流程：
  1) 复现逐年 fade 统计（4h 与 1h）
  2) 每个候选变量在信号样本上三分位，看 fade 5 根收益随变量单调性 + 2026 分位分布
  3) 救援检验：阈值用 2024-2025 信号的中位数定（训练期），2026 作样本外评估
  4) 1h 交叉验证同一批变量

用法: python3 fade_filter.py   # 输出 data/fade_filter_<日期>.log 前缀的控制台报告
"""

import os
import statistics
import sys
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from pattern_stats import EMA_FAST, EMA_SLOW, load_klines, ema_series, PATTERNS
from pattern_robustness import sma_series

HOLD = 5
ETH_4H = os.path.join("data", "um_ETHUSDT_4h.csv")
ETH_1H = os.path.join("data", "um_ETHUSDT_1h.csv")
BTC_4H = os.path.join("data", "um_BTCUSDT_4h.csv")
BTC_1H = os.path.join("data", "um_BTCUSDT_1h.csv")


def year_of(ts_ms):
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).year


# ---------------------------------------------------------------- 状态变量
def prep_states(bars, btc_bars):
    """返回 (state_fn, meta)。state_fn(i) -> dict(变量名 -> float|None)，只用历史信息。"""
    closes = [b["c"] for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW)
    sma200 = sma_series(closes, 200)
    vol_sma = sma_series([b["v"] for b in bars], 20)
    # 20 根收盘-收盘收益的波动率（总体标准差）
    rets = [None] + [(closes[i] / closes[i - 1] - 1) * 100
                     for i in range(1, len(closes))]
    rv20 = [None] * len(bars)
    for i in range(20, len(bars)):
        rv20[i] = statistics.pstdev(rets[i - 19:i + 1])
    atr20 = [None] * len(bars)
    for i in range(19, len(bars)):
        atr20[i] = statistics.mean((bars[j]["h"] - bars[j]["l"]) / bars[j]["o"] * 100
                                   for j in range(i - 19, i + 1))
    # BTC 状态按信号时间戳对齐
    btc_by_t = {b["t"]: j for j, b in enumerate(btc_bars)}
    btc_closes = [b["c"] for b in btc_bars]
    btc_sma200 = sma_series(btc_closes, 200)

    def state_fn(i):
        c = bars[i]["c"]
        d = {}
        d["sma200_dist"] = (c / sma200[i] - 1) * 100 if sma200[i] else None
        d["sma200_slope"] = ((sma200[i] / sma200[i - 20] - 1) * 100
                             if sma200[i] and i >= 20 and sma200[i - 20] else None)
        d["ema20_slope"] = ((ema_fast[i] / ema_fast[i - 5] - 1) * 100
                            if i >= 5 and ema_fast[i - 5] else None)
        d["ema20_50_spread"] = ((ema_fast[i] / ema_slow[i] - 1) * 100
                                if ema_slow[i] else None)
        d["dist_ema20"] = (c / ema_fast[i] - 1) * 100 if ema_fast[i] else None
        j0 = max(i - 199, 0)
        lo = min(b["l"] for b in bars[j0:i + 1])
        hi = max(b["h"] for b in bars[j0:i + 1])
        d["pos200"] = (c - lo) / (hi - lo) * 100 if hi > lo else None
        d["ret20"] = (c / bars[i - 20]["c"] - 1) * 100
        d["ret100"] = (c / bars[i - 100]["c"] - 1) * 100 if i >= 100 else None
        d["rv20"] = rv20[i]
        d["atr20"] = atr20[i]
        d["bar_range"] = (bars[i]["h"] - bars[i]["l"]) / bars[i]["o"] * 100
        d["vol_ratio"] = (bars[i]["v"] / vol_sma[i]
                          if vol_sma[i] else None)
        j = btc_by_t.get(bars[i]["t"])
        if j is not None:
            d["btc_sma200_dist"] = ((btc_closes[j] / btc_sma200[j] - 1) * 100
                                    if btc_sma200[j] else None)
            d["btc_ret20"] = ((btc_closes[j] / btc_closes[j - 20] - 1) * 100
                              if j >= 20 else None)
        return d

    return state_fn


# ---------------------------------------------------------------- 主分析
def fmt(rs):
    if not rs:
        return "n=0"
    win = sum(1 for x in rs if x > 0) / len(rs) * 100
    return f"n={len(rs):<4} 胜率{win:5.1f}% 均值{statistics.mean(rs):+.3f}%"


def analyze(path, btc_path, title):
    bars = load_klines(path)
    btc = load_klines(btc_path)
    closes = [b["c"] for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW)
    state_fn = prep_states(bars, btc)

    sig = [i for i in range(len(bars))
           if i + HOLD < len(bars) and PATTERNS["engulf_pullback"](bars, i, ema_fast, ema_slow)]
    fade = [(bars[i]["t"], -(bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100)
            for i in sig]
    years = sorted({year_of(t) for t, _ in fade})

    print(f"\n{'=' * 100}\n{title}  fade 吞没（做空做多吞没信号，持有 {HOLD} 根）\n{'=' * 100}")
    print(f"K 线 {len(bars)} 根  信号 n={len(fade)}")

    # 1) 逐年复现（与 README 第三轮口径一致：差值 = fade 均值 - 同年做空基准）
    print(f"\n[1] 逐年复现")
    for y in years:
        f = [r for t, r in fade if year_of(t) == y]
        base = [-((bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100)
                for i in range(len(bars) - HOLD) if year_of(bars[i]["t"]) == y]
        print(f"  {y}: {fmt(f)}  (做空基准 {statistics.mean(base):+.3f}%, "
              f"差 {statistics.mean(f) - statistics.mean(base):+.3f}%)")

    # 2) 变量三分位（阈值取 2024-2025 信号，避免 2026 信息泄漏；2026 为样本外）
    print(f"\n[2] 候选状态变量 × 三分位（阈值取 2024-2025；组列为 2024-2025 fade 5 根收益）")
    states = [state_fn(i) for i in sig]
    names = list(states[0].keys())
    print(f"  {'变量':<16}{'低组(train)':<30}{'中组(train)':<30}{'高组(train)':<30}  2026: 低/中/高 均值(n)")
    for name in names:
        train_pairs = [(s[name], r) for s, (t, r) in zip(states, fade)
                       if s[name] is not None and year_of(t) < 2026]
        if len(train_pairs) < 30:
            continue
        q1, q2 = statistics.quantiles([v for v, _ in train_pairs], n=3)
        grp = lambda v: 0 if v <= q1 else (2 if v > q2 else 1)
        groups = [[], [], []]
        groups_26 = [[], [], []]
        for s, (t, r) in zip(states, fade):
            v = s[name]
            if v is None:
                continue
            g = grp(v)
            (groups if year_of(t) < 2026 else groups_26)[g].append(r)
        cells = "".join(f"{fmt(groups[g]):<32}" for g in range(3))
        c26 = " / ".join(f"{statistics.mean(g):+.2f}%({len(g)})" if g else "-"
                         for g in groups_26)
        print(f"  {name:<16}{cells}  {c26}")

    # 3) 救援检验：阈值取 2024-2025 中位数，2026 样本外
    print(f"\n[3] 救援检验（阈值 = 2024-2025 信号中位数；fav 方向按 2024-2025 收益定）")
    print(f"  {'变量':<16}{'fav侧':<6}{'训练fav':<28}{'训练unfav':<28}{'2026 fav':<20}{'2026 unfav':<20}")
    for name in names:
        train, test = [], []
        for s, (t, r) in zip(states, fade):
            v = s[name]
            if v is None:
                continue
            (train if year_of(t) < 2026 else test).append((v, r))
        if len(train) < 30:
            continue
        med = statistics.median(v for v, _ in train)
        hi = [r for v, r in train if v > med]
        lo = [r for v, r in train if v <= med]
        if not hi or not lo:
            continue
        fav_hi = statistics.mean(hi) >= statistics.mean(lo)
        fav = (lambda v: v > med) if fav_hi else (lambda v: v <= med)
        t_fav = hi if fav_hi else lo
        t_unf = lo if fav_hi else hi
        te_fav = [r for v, r in test if fav(v)]
        te_unf = [r for v, r in test if not fav(v)]
        print(f"  {name:<16}{'>med' if fav_hi else '<=med':<6}"
              f"{fmt(t_fav):<28}{fmt(t_unf):<28}"
              f"{fmt(te_fav):<20}{fmt(te_unf):<20}")

    # 4) 头部候选逐年明细：fade 均值 vs 同状态做空基准（未计费）
    print(f"\n[4] 头部候选逐年明细（fav 状态内，fade 均值 vs 同状态全 K 线做空基准）")
    for name in ("ema20_50_spread", "atr20", "rv20"):
        train = [(s[name], r) for s, (t, r) in zip(states, fade)
                 if s[name] is not None and year_of(t) < 2026]
        if len(train) < 30:
            continue
        med = statistics.median(v for v, _ in train)
        hi = [r for v, r in train if v > med]
        lo = [r for v, r in train if v <= med]
        fav_hi = statistics.mean(hi) >= statistics.mean(lo)
        fav = (lambda v: v > med) if fav_hi else (lambda v: v <= med)
        print(f"\n  [{name} {'>med' if fav_hi else '<=med'}，阈值={med:.3f}]")
        for y in years:
            f = [r for s, (t, r) in zip(states, fade)
                 if s[name] is not None and fav(s[name]) and year_of(t) == y]
            b = [-(bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100
                 for i in range(len(bars) - HOLD)
                 if year_of(bars[i]["t"]) == y
                 and state_fn(i)[name] is not None and fav(state_fn(i)[name])]
            if not f:
                print(f"    {y}: 无信号（条件基准 n={len(b)} 均值 {statistics.mean(b):+.3f}%）")
                continue
            print(f"    {y}: fade {fmt(f)}  条件基准 {statistics.mean(b):+.3f}%"
                  f"(n={len(b)})  差 {statistics.mean(f) - statistics.mean(b):+.3f}%"
                  f"  费后 {statistics.mean(f) - 0.08:+.3f}%")


def main():
    analyze(ETH_4H, BTC_4H, "=== ETH 4h（um_ETHUSDT_4h）")
    analyze(ETH_1H, BTC_1H, "=== ETH 1h（um_ETHUSDT_1h，交叉验证）")


if __name__ == "__main__":
    main()
