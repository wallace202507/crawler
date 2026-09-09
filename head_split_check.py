#!/usr/bin/env python3
"""头部通过品种分半稳定性复核（费后均值>1% 的 43 条记录）

对筛查 CSV 中费后均值 >1% 且通过判定（>基准、PF>1.05）的 43 条品种×形态记录，
用 data/screen4h/ 重新下载的 4h 数据（2024-01 ~ 2026-08，比筛查时多两个月），
把每个品种的 K 线按根数对半分，两半各自按筛查口径核算（持有 5 根、去重叠、
费 0.08% 双边），看优势是双半稳定、集中在单半、还是已随新数据消失。

判定（每半）：n>=20 且 费后均值>0 且 >同半基准 且 PF>1.05。
用法: python3 head_split_check.py
"""

import csv
import os
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from pattern_stats import EMA_FAST, EMA_SLOW, PATTERNS, load_klines, ema_series

HOLD = 5
FEE_RT = 0.08
SCREEN_CSV = os.path.join("data", "screen_um_perps_20260730.csv")
POOL_DIR = os.path.join("data", "screen4h")
MIN_HALF_N = 20


def head_rows():
    """筛查 CSV 中费后均值>1% 且通过判定的 43 条记录。"""
    rows = []
    with open(SCREEN_CSV, newline="") as f:
        for r in csv.DictReader(f):
            net, base, pf = float(r["net_mean"]), float(r["base_net"]), float(r["pf"])
            if net > 1.0 and net > base and pf > 1.05:
                rows.append(r)
    return rows


def calc(bars, pname):
    """半个品种窗口的筛查口径核算（与 screen_um_perps.screen_symbol 同口径，去掉 n>=40 门槛）。"""
    if len(bars) < 100:
        return None
    closes = [b["c"] for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW)
    detector = PATTERNS[pname]
    base = [(bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100
            for i in range(len(bars) - HOLD)]
    base_net = statistics.mean(base) - FEE_RT
    sig, next_free = [], -1
    for i in range(len(bars) - HOLD):
        if i < next_free:
            continue
        if detector(bars, i, ema_fast, ema_slow):
            sig.append(i)
            next_free = i + HOLD
    gross = [(bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100 for i in sig]
    net = [g - FEE_RT for g in gross]
    if not net:
        return {"n": 0}
    wins = [x for x in net if x > 0]
    losses = [x for x in net if x <= 0]
    pf = sum(wins) / abs(sum(losses)) if losses and sum(losses) else float("inf")
    return {"n": len(net), "win": len(wins) / len(net) * 100,
            "net_mean": statistics.mean(net), "net_median": statistics.median(net),
            "pf": pf, "base_net": base_net}


def cell(s):
    if s is None or not s.get("n"):
        return "n=0"
    return f"n={s['n']:<3} {s['net_mean']:+.3f}% 胜{s['win']:.0f}% PF{s['pf']:.2f}"


def main():
    rows = head_rows()
    print(f"头部记录 {len(rows)} 条（费后均值>1% 且通过判定）\n")
    print(f"{'品种':<16}{'形态':<12}{'筛查费后':>9} | {'前半':<30} | {'后半':<30} | 判定")
    stable = one_side = both_fail = no_data = 0
    details = []
    for r in rows:
        sym, pname = r["symbol"], r["pattern"]
        path = os.path.join(POOL_DIR, f"{sym}_4h.csv")
        if not os.path.exists(path):
            both_fail += 1
            print(f"{sym:<16}{pname:<12}{float(r['net_mean']):>+8.2f}% | 数据缺失")
            continue
        bars = load_klines(path)
        m = len(bars) // 2
        s1, s2 = calc(bars[:m], pname), calc(bars[m:], pname)
        if not s1 or not s2 or not s1.get("n") or not s2.get("n"):
            no_data += 1
            verdict = "样本不足"
        else:
            pass1 = s1["n"] >= MIN_HALF_N and s1["net_mean"] > 0 and \
                s1["net_mean"] > s1["base_net"] and s1["pf"] > 1.05
            pass2 = s2["n"] >= MIN_HALF_N and s2["net_mean"] > 0 and \
                s2["net_mean"] > s2["base_net"] and s2["pf"] > 1.05
            if pass1 and pass2:
                stable += 1
                verdict = "双半通过"
            elif pass1 or pass2:
                one_side += 1
                verdict = "单半通过"
            else:
                both_fail += 1
                verdict = "双半不通过"
        print(f"{sym:<16}{pname:<12}{float(r['net_mean']):>+8.2f}% | {cell(s1):<30} | "
              f"{cell(s2):<30} | {verdict}")
        details.append((verdict, sym, pname))

    print(f"\n汇总: 双半通过 {stable} / 单半通过 {one_side} / 双半不通过 {both_fail} "
          f"/ 样本不足 {no_data}（共 {len(rows)} 条）")


if __name__ == "__main__":
    main()
