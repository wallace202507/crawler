#!/usr/bin/env python3
"""265 个通过品种的组合级验证：全部 pin 信号等权合成权益曲线

问题（README 第八轮遗留）：第八轮筛查 265 个品种通过（304 条记录，多重比较下
大量运气成分）。若 pin 的"低点承接"效应是真实截面效应，把全部 pin 信号在
组合层面等权合成，应看到显著为正、逐年稳定且回撤可控的权益曲线——
组合级检验比单品种分半有更强的统计功效。

口径：与筛查一致——pin 做多、信号收盘入场、持有 5 根、去重叠（品种内）、
费 0.08% 双边。组合合成两种口径：
  A) 顺序满仓复利（与第四轮同口径的理论值，会夸大净值与回撤）
  B) 固定仓位复利（每笔名义 1%，接近实盘分仓）
全部交易落盘 data/pin_pool_trades_<日期>.csv。

用法: python3 pin_pool_validate.py
"""

import csv
import glob
import os
import statistics
import sys
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from pattern_stats import EMA_FAST, EMA_SLOW, PATTERNS, load_klines, ema_series

HOLD = 5
FEE_RT = 0.08
POOL_DIR = os.path.join("data", "screen4h")
SCREEN_CSV = os.path.join("data", "screen_um_perps_20260730.csv")


def year_of(ts):
    return datetime.fromtimestamp(ts / 1000, tz=timezone.utc).year


def pool_symbols():
    """筛查 CSV 中通过判定的独立品种（与 download_screen_pool.py 同条件）。"""
    out = set()
    with open(SCREEN_CSV, newline="") as f:
        for r in csv.DictReader(f):
            net, base, pf = float(r["net_mean"]), float(r["base_net"]), float(r["pf"])
            if net > 0 and net > base and pf > 1.05:
                out.add(r["symbol"])
    return sorted(out)


def pin_passed_symbols():
    """pin 形态通过判定的品种子集。"""
    out = set()
    with open(SCREEN_CSV, newline="") as f:
        for r in csv.DictReader(f):
            if r["pattern"] != "pin_at_low":
                continue
            net, base, pf = float(r["net_mean"]), float(r["base_net"]), float(r["pf"])
            if net > 0 and net > base and pf > 1.05:
                out.add(r["symbol"])
    return out


def symbol_trades(bars):
    """一个品种的去重叠 pin 交易列表 [(entry_t, exit_t, net_pct), ...]。"""
    if len(bars) < 100:
        return []
    closes = [b["c"] for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW)
    sig, next_free = [], -1
    for i in range(len(bars) - HOLD):
        if i < next_free:
            continue
        if PATTERNS["pin_at_low"](bars, i, ema_fast, ema_slow):
            sig.append(i)
            next_free = i + HOLD
    out = []
    for i in sig:
        gross = (bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100
        out.append((bars[i]["t"], bars[i + HOLD]["t"], gross - FEE_RT))
    return out


def equity_curve(trades, size):
    """按入场时间排序复利。size=1 顺序满仓；size<1 固定仓位。返回 (净值, 最大回撤)。"""
    eq = peak = 1.0
    maxdd = 0.0
    for _, _, net in sorted(trades):
        eq *= 1 + net / 100 * size
        peak = max(peak, eq)
        maxdd = max(maxdd, peak / eq - 1)
    return eq, maxdd


def stats_line(label, nets):
    if not nets:
        print(f"  {label:<28} n=0")
        return
    win = sum(1 for x in nets if x > 0) / len(nets) * 100
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    pf = sum(wins) / abs(sum(losses)) if losses and sum(losses) else float("inf")
    se = statistics.pstdev(nets) / len(nets) ** 0.5
    print(f"  {label:<28} n={len(nets):<6} 胜率{win:5.1f}% 均值{statistics.mean(nets):+.3f}% "
          f"中位{statistics.median(nets):+.3f}% PF{pf:4.2f} 标准误{se:.3f}% "
          f"z={statistics.mean(nets) / se:+.1f}")


def main():
    syms = pool_symbols()
    pin_syms = pin_passed_symbols()
    print(f"通过品种 {len(syms)} 个，其中 pin 通过 {len(pin_syms)} 个")

    all_trades, pinpass_trades = [], []
    baseline_nets = []
    per_sym_pos = {}
    missing = 0
    for sym in syms:
        path = os.path.join(POOL_DIR, f"{sym}_4h.csv")
        if not os.path.exists(path):
            missing += 1
            continue
        bars = load_klines(path)
        trades = symbol_trades(bars)
        for t in trades:
            all_trades.append((sym,) + t)
            if sym in pin_syms:
                pinpass_trades.append((sym,) + t)
        nets = [n for _, _, n in trades]
        per_sym_pos[sym] = (len(nets), statistics.mean(nets) if nets else 0.0)
        baseline_nets.extend(
            (bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100 - FEE_RT
            for i in range(len(bars) - HOLD))
    if missing:
        print(f"[warn] {missing} 个品种数据缺失")

    out_path = f"data/pin_pool_trades_{datetime.now(timezone.utc):%Y%m%d}.csv"
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "entry_ms", "exit_ms", "net_pct"])
        w.writerows(all_trades)
    print(f"全部 pin 交易 -> {out_path}（{len(all_trades)} 笔）\n")

    print("=== [1] 池内组合统计（费后，pin 持有 5 根） ===")
    stats_line("全部 265 品种 pin", [t[3] for t in all_trades])
    stats_line("仅 pin 通过品种 (208)", [t[3] for t in pinpass_trades])
    stats_line("无条件基准（全部K线-费）", baseline_nets)

    print("\n=== [2] 逐年合并（全部 pin，按入场年） ===")
    for y in sorted({year_of(t[1]) for t in all_trades}):
        stats_line(str(y), [t[3] for t in all_trades if year_of(t[1]) == y])

    print("\n=== [3] 权益曲线（按入场时间排序复利） ===")
    eq1, dd1 = equity_curve([t[1:] for t in all_trades], 1.0)
    eqf, ddf = equity_curve([t[1:] for t in all_trades], 0.01)
    print(f"  顺序满仓复利（理论口径）: 净值 {eq1:,.2f}  最大回撤 {dd1 * 100:.1f}%")
    print(f"  固定 1% 仓位复利（接近分仓）: 净值 {eqf:,.4f}  最大回撤 {ddf * 100:.2f}%")

    print("\n=== [4] 集中度与品种分散 ===")
    cnt = {}
    for s, _, _, _ in all_trades:
        cnt[s] = cnt.get(s, 0) + 1
    top10 = sum(sorted(cnt.values(), reverse=True)[:10])
    pos_syms = sum(1 for n, m in per_sym_pos.values() if m > 0)
    print(f"  品种交易数: 中位 {statistics.median(cnt.values()):.0f} 笔/品种，"
          f"top10 品种占 {top10 / len(all_trades) * 100:.1f}% 交易")
    print(f"  品种层面费后均值为正: {pos_syms}/{len(per_sym_pos)}")
    worst = sorted(per_sym_pos.items(), key=lambda kv: kv[1][1])[:3]
    print(f"  最差 3 品种（均值%）: " +
          ", ".join(f"{s} {m:+.2f}(n={n})" for s, (n, m) in worst))


if __name__ == "__main__":
    main()
