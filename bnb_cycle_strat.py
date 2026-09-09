#!/usr/bin/env python3
"""BNB 双周期策略样本外检验与最优策略指定

背景：第四轮完整核算确认"BNB 4h pin 做多、持有 5 根"在 2024-01 起样本内费后
+0.493%/笔、PF 1.66、逐年全正；第六~八轮降级为"待样本外验证的假设"。
本脚本把候选策略拿到 2019-2021 / 2023-2025 两个它没见过的周期上检验：
  - 期货口径（um_BNBUSDT_4h.csv，2020-02 起，与验证集同源）
  - 现货口径（spot_BNBUSDT_4h.csv，覆盖完整 2019-2021，作平行交叉验证）

候选（预注册 4 个，全部做多、去重叠、费 0.08% 双边）：
  1) pin 持有5根（样本内冠军）   2) pin 持有5根 + SL3%
  3) 吞没回调 持有5根            4) 吞没回调 持有5根 + SL3%

判定标准：两窗口费后均值 >0 且均跑赢同窗口无条件基准，再看 PF / 逐年稳定性 /
最差单笔（5x 强平约束）。

用法: python3 bnb_cycle_strat.py
"""

import os
import sys
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from pattern_stats import load_klines
from leverage5_eval import signals, deoverlap, sim_trade, FEE_RT, LEV

WINDOWS = [("2019-01-01", "2021-12-31", "2019-2021"),
           ("2023-01-01", "2025-12-31", "2023-2025")]

CANDIDATES = [("pin 持有5根", "pin", None),
              ("pin + SL3%", "pin", 3),
              ("吞没 持有5根", "engulf", None),
              ("吞没 + SL3%", "engulf", 3)]


def date_of(b):
    return datetime.fromtimestamp(b["t"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def in_window(bars, d0, d1):
    lo = next((i for i, b in enumerate(bars) if date_of(b) >= d0), len(bars))
    hi = next((i for i, b in enumerate(bars) if date_of(b) > d1), len(bars))
    return lo, hi


def baseline(bars, lo, hi, hold=5):
    """窗口内无条件 5 根前向收益均值（费前）。"""
    rets = [(bars[i + hold]["c"] / bars[i]["c"] - 1) * 100
            for i in range(lo, hi - hold)]
    return sum(rets) / len(rets) if rets else float("nan")


def run(bars, lo, hi, pname, sl):
    idxs = [i for i in signals(bars, pname) if lo <= i < hi - 5]
    idxs = deoverlap(idxs)
    trades = []                       # (year, 费后净收益%)
    for i in idxs:
        ret, _ = sim_trade(bars, i, sl)
        trades.append((int(date_of(bars[i])[:4]), ret - FEE_RT))
    return trades


def report(label, trades, base):
    n = len(trades)
    if n < 15:
        print(f"  {label:<16} n={n} 样本太少，跳过")
        return None
    rets = [r for _, r in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    pf = (sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else float("inf")
    mean = sum(rets) / n
    srt = sorted(rets)
    med = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2
    eq, peak, maxdd = 1.0, 1.0, 0.0
    for r in rets:
        eq *= 1 + r / 100
        peak = max(peak, eq)
        maxdd = min(maxdd, eq / peak - 1)
    yrs = {}
    for y, r in trades:
        yrs.setdefault(y, []).append(r)
    yr_s = "  ".join(f"{y}:{sum(v) / len(v):+.2f}(n{len(v)})" for y, v in sorted(yrs.items()))
    beat = "跑赢" if mean > base else "跑输"
    print(f"  {label:<16} n={n:<4} 胜率{len(wins) / n * 100:>5.1f}%  "
          f"均值{mean:+.3f}% 中位{med:+.3f}% PF{pf:>5.2f}  "
          f"最差{min(rets):+.1f}% 回撤{maxdd * 100:>5.1f}%  5x均值{mean * LEV:>+5.2f}%  "
          f"{beat}基准 | {yr_s}")
    return {"mean": mean, "pf": pf, "n": n, "beat": mean > base, "worst": min(rets)}


def main():
    for csv_path, src in [("data/um_BNBUSDT_4h.csv", "U本位永续"),
                          ("data/spot_BNBUSDT_4h.csv", "现货")]:
        if not os.path.exists(csv_path):
            print(f"[缺数据] {csv_path}")
            continue
        bars = load_klines(csv_path)
        print(f"\n===== {src} {csv_path}（{date_of(bars[0])} ~ {date_of(bars[-1])}）=====")
        for d0, d1, wlabel in WINDOWS:
            lo, hi = in_window(bars, d0, d1)
            if hi - lo < 100:
                print(f"\n-- {wlabel}: 窗口内仅 {hi - lo} 根，跳过")
                continue
            bh = (bars[hi - 1]["c"] / bars[lo]["o"] - 1) * 100
            base = baseline(bars, lo, hi)
            print(f"\n-- {wlabel}（{hi - lo} 根）买入持有 {bh:+.0f}%  "
                  f"5根无条件基准 {base:+.3f}%")
            for clabel, pname, sl in CANDIDATES:
                trades = run(bars, lo, hi, pname, sl)
                report(clabel, trades, base)


if __name__ == "__main__":
    main()
