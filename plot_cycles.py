#!/usr/bin/env python3
"""五个品种 × 两个牛熊周期（2019-2021 / 2023-2025）现货日 K 对比图

每个品种输出一张 PNG：上图 2019-2021，下图 2023-2025，蜡烛 + 成交量，红涨绿跌。
数据来自 data/spot_<SYM>_1d.csv（先跑 download_um_klines.py --spot）。

用法:
  python3 plot_cycles.py                      # 默认 BTC/ETH/BNB/XRP/XLM 五个品种
  python3 plot_cycles.py BTCUSDT XLMUSDT      # 指定品种
"""

import os
import sys
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")                    # 无显示环境，直接写文件
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection

from pattern_stats import load_klines

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

UP, DOWN = "#d13438", "#1a9e54"          # 红涨绿跌

SYMBOLS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPUSDT", "XLMUSDT"]
PERIODS = [("2019-01-01", "2021-12-31", "2019-2021"),
           ("2023-01-01", "2025-12-31", "2023-2025")]


def date_of(b):
    return datetime.fromtimestamp(b["t"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def draw_period(axp, axv, bars, sym, label):
    idx = list(range(len(bars)))
    colors = [UP if b["c"] >= b["o"] else DOWN for b in bars]
    dates = [date_of(b) for b in bars]

    wicks = LineCollection([[(i, b["l"]), (i, b["h"])] for i, b in zip(idx, bars)],
                           colors=colors, linewidths=0.7)
    axp.add_collection(wicks)
    axp.bar(idx, [b["c"] - b["o"] for b in bars], width=0.7,
            bottom=[min(b["o"], b["c"]) for b in bars], color=colors, edgecolor=colors)
    axp.set_xlim(-1, len(bars))
    axp.set_ylim(min(b["l"] for b in bars), max(b["h"] for b in bars))
    axp.grid(alpha=0.25)
    first, last = bars[0], bars[-1]
    chg = (last["c"] / first["o"] - 1) * 100
    axp.text(0.01, 0.97,
             f"{sym} 现货日K {label}（{dates[0]} ~ {dates[-1]}，"
             f"{len(bars)} 根，区间 {chg:+.0f}%）",
             transform=axp.transAxes, fontsize=11, va="top",
             bbox={"facecolor": "white", "alpha": 0.75, "edgecolor": "none"})
    axp.set_ylabel("价格 (USDT)")

    axv.bar(idx, [b["v"] for b in bars], width=0.7, color=colors)
    axv.set_ylabel("成交量")
    vmax = max(b["v"] for b in bars)
    unit, usuffix = ((1e9, "B") if vmax >= 1e9 else
                     (1e6, "M") if vmax >= 1e6 else
                     (1e3, "K") if vmax >= 1e3 else (1, ""))
    axv.yaxis.set_major_formatter(
        matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / unit:.0f}{usuffix}"))
    axv.grid(alpha=0.25)

    step = max(1, len(bars) // 8)
    ticks = idx[::step]
    axv.set_xticks(ticks)
    axv.set_xticklabels([dates[i] for i in ticks], rotation=30, ha="right",
                        fontsize=8)


def plot_symbol(sym: str, out_dir: str = "data"):
    csv_path = os.path.join("data", f"spot_{sym}_1d.csv")
    if not os.path.exists(csv_path):
        print(f"[跳过] {csv_path} 不存在，先跑 download_um_klines.py {sym} -i 1d "
              f"--start 2019-01 --spot")
        return
    bars = load_klines(csv_path)
    windows = []
    for d0, d1, label in PERIODS:
        sel = [b for b in bars if d0 <= date_of(b) <= d1]
        if not sel:
            print(f"[警告] {sym} {label} 区间无数据")
            return
        windows.append((sel, label))

    fig, axes = plt.subplots(
        4, 1, figsize=(16, 12),
        gridspec_kw={"height_ratios": [3, 0.7, 3, 0.7], "hspace": 0.28})
    for (sel, label), (axp, axv) in zip(windows, [(axes[0], axes[1]), (axes[2], axes[3])]):
        draw_period(axp, axv, sel, sym, label)
    fig.suptitle(f"{sym} 两轮周期现货日K对比", fontsize=14)

    out_path = os.path.join(out_dir, f"spot_{sym}_cycles.png")
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"已保存 {out_path}")


def main():
    syms = [s.upper() for s in sys.argv[1:]] or SYMBOLS
    for sym in syms:
        plot_symbol(sym)


if __name__ == "__main__":
    main()
