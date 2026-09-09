#!/usr/bin/env python3
"""5 倍杠杆做多视角的价格行为策略核算

在项目既有研究（README 第二~八轮）基础上，回答"5x 杠杆做多，哪个策略受益最大"：
5x 改变的不是期望的方向，而是三件事的权重——
  1) 手续费在保证金上 ×5（双边 0.08% -> 每笔 0.4% 保证金）
  2) 强平线：满仓 5x 标的大约 -20% 即清零，单笔尾部风险成为首要约束
  3) 回撤在保证金上 ×5，顺序满仓复利的最大回撤决定仓位上限

核算内容：
  A) 6 个主力品种 4h pin / 吞没回调做多，持有 5 根、去重叠，对比 1x 费后与 5x 保证金口径
     （含强平次数、最差单笔、顺序复利最大回撤），及 SL2%/SL3% 仅止损变体
  B) 第八轮全品种筛查库按 5x 保证金期望排序（假设库，非交易名单）

用法: python3 leverage5_eval.py
"""

import csv
import glob
import math
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from pattern_stats import (load_klines, ema_series, detect_pin_at_low,
                           detect_engulf_pullback)

LEV = 5
FEE_RT = 0.08          # 双边手续费 %（标的口径，taker 0.04%/边）
HOLD = 5               # 持有根数（4h K线）
BAR_MS = 4 * 3600 * 1000
LIQ = -100 / LEV       # 满仓 5x 强平线：标的 -20%（未计维持保证金，偏宽松）

DETECTORS = {"pin": detect_pin_at_low, "engulf": detect_engulf_pullback}


def signals(bars, name):
    ema_f, ema_s = ema_series([b["c"] for b in bars], 20), ema_series([b["c"] for b in bars], 50)
    det = DETECTORS[name]
    return [i for i in range(len(bars)) if i + HOLD < len(bars) and det(bars, i, ema_f, ema_s)]


def deoverlap(idxs):
    """持仓期间（信号后 HOLD 根内）跳过新信号。"""
    out, next_free = [], -1
    for i in idxs:
        if i >= next_free:
            out.append(i)
            next_free = i + HOLD
    return out


def sim_trade(bars, i, sl=None):
    """信号收盘入场，持有到 i+HOLD 收盘或触发止损（同根按止损，保守）。
    返回 (标的净收益%, 期间最大不利偏移%)，均未扣费。"""
    entry = bars[i]["c"]
    mae = 0.0
    for j in range(i + 1, i + HOLD + 1):
        mae = min(mae, (bars[j]["l"] / entry - 1) * 100)
        if sl is not None and bars[j]["l"] <= entry * (1 - sl / 100):
            return -sl, mae
    ret = (bars[i + HOLD]["c"] / entry - 1) * 100
    return ret, mae


def stats_line(trades):
    """trades: 标的净收益%列表（已扣费）。返回 1x 与 5x 两套统计。"""
    n = len(trades)
    if n == 0:
        return None
    m_net = [t for t in trades]
    mgn = [t * LEV for t in m_net]
    liq = sum(1 for t in m_net if t <= LIQ)
    eq, peak, maxdd = 1.0, 1.0, 0.0
    for t in mgn:
        eq *= max(0.0, 1 + t / 100)      # 单笔 -100% 即爆仓归零
        peak = max(peak, eq)
        maxdd = min(maxdd, eq / peak - 1)
    wins = [t for t in mgn if t > 0]
    losses = [t for t in mgn if t <= 0]
    pf = (sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else float("inf")
    return {
        "n": n,
        "mean1x": sum(m_net) / n,
        "mean5x": sum(mgn) / n,
        "win": len(wins) / n * 100,
        "pf": pf,
        "worst5x": min(mgn),
        "liq": liq,
        "maxdd5x": maxdd * 100,
        "eq5x": eq,
    }


def main():
    print(f"杠杆 {LEV}x | 双边费 {FEE_RT}%（标的）= 保证金 {FEE_RT * LEV:.1f}%/笔 | "
          f"强平线 标的 {LIQ:.0f}% | 4h 持有 {HOLD} 根、去重叠\n")

    # ---------- A) 主力品种 ----------
    paths = sorted(glob.glob("data/um_*_4h.csv"))
    print("== A. 主力品种：1x 费后 -> 5x 保证金口径 ==")
    print(f"{'策略':<26}{'n':>5}{'均值1x%':>9}{'均值5x%':>9}{'胜率%':>7}"
          f"{'PF':>6}{'最差5x%':>9}{'强平':>5}{'回撤5x%':>9}{'净值5x':>8}")
    for path in paths:
        sym = os.path.basename(path)[3:-7]
        bars = load_klines(path)
        for pname in ("pin", "engulf"):
            idxs = deoverlap(signals(bars, pname))
            for sl in (None, 3, 2):
                trades = []
                for i in idxs:
                    ret, _ = sim_trade(bars, i, sl)
                    trades.append(ret - FEE_RT)
                st = stats_line(trades)
                if not st or st["n"] < 20:
                    continue
                sl_tag = f" SL{sl}%" if sl else ""
                print(f"{sym[:9]:<9} {pname:<7}{sl_tag:<6}  "
                      f"{st['n']:>5}{st['mean1x']:>9.3f}{st['mean5x']:>9.2f}"
                      f"{st['win']:>7.1f}{st['pf']:>6.2f}{st['worst5x']:>9.1f}"
                      f"{st['liq']:>5}{st['maxdd5x']:>9.1f}{st['eq5x']:>8.2f}")
        print()

    # ---------- B) 全品种筛查库 ----------
    screen = "data/screen_um_perps_20260730.csv"
    if os.path.exists(screen):
        rows = []
        with open(screen, newline="") as f:
            for r in csv.DictReader(f):
                n = int(r["n"])
                net, base, pf = float(r["net_mean"]), float(r["base_net"]), float(r["pf"])
                if n >= 40 and net > 0 and net > base and pf > 1.05:
                    rows.append((r["symbol"], r["pattern"], n, float(r["win"]), net, pf))
        rows.sort(key=lambda x: -x[4])
        print("== B. 全品种筛查库 Top15（按 5x 保证金期望排序，假设库非交易名单）==")
        print(f"{'品种':<16}{'形态':<17}{'n':>5}{'胜率%':>7}{'净均值1x%':>10}"
              f"{'期望5x%/笔':>11}{'PF':>6}")
        for sym, pat, n, win, net, pf in rows[:15]:
            print(f"{sym:<16}{pat:<17}{n:>5}{win:>7.1f}{net:>10.3f}"
                  f"{net * LEV:>11.2f}{pf:>6.2f}")
        thin = sum(1 for r in rows if r[4] < 0.5)
        print(f"（通过合计 {len(rows)} 条，其中净均值 <0.5% 的薄优势 {thin} 条）")

    print("\n注：均值5x = 标的净收益 × 5；最差5x 同理；强平按标的 -20% 简化线"
          "（未计维持保证金，实际更苛刻）；净值/回撤为顺序满仓复利，仅用于比较，"
          "不代表可执行仓位。")


if __name__ == "__main__":
    main()
