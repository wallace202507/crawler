#!/usr/bin/env python3
"""把 K 线 CSV 画成蜡烛图保存到本地（蜡烛 + 成交量，红涨绿跌）

用法:
  python3 plot_daily.py                              # 默认 data/um_BNBUSDT_1d.csv 近 5 年
  python3 plot_daily.py data/um_BTCUSDT_1d.csv --years 3
  python3 plot_daily.py -o charts/btc.png            # 指定输出路径
"""

import argparse
import os
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")                    # 无显示环境，直接写文件
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection

from pattern_stats import load_klines

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

UP, DOWN = "#d13438", "#1a9e54"          # 红涨绿跌
DAY_MS = 86400 * 1000


def plot(csv_path: str, years: float, out_path: str):
    bars = load_klines(csv_path)
    if not bars:
        print("没有数据")
        return
    cutoff = bars[-1]["t"] - int(years * 365.25 * DAY_MS)
    bars = [b for b in bars if b["t"] >= cutoff]
    sym = os.path.basename(csv_path).split("_")[1]
    interval = os.path.basename(csv_path).rsplit("_", 1)[-1].replace(".csv", "")

    idx = list(range(len(bars)))
    colors = [UP if b["c"] >= b["o"] else DOWN for b in bars]
    dates = [datetime.fromtimestamp(b["t"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
             for b in bars]

    fig, (ax, axv, axr) = plt.subplots(
        3, 1, figsize=(16, 9), sharex=True,
        gridspec_kw={"height_ratios": [3, 1, 1], "hspace": 0.06})

    # 影线
    wicks = LineCollection([[(i, b["l"]), (i, b["h"])] for i, b in zip(idx, bars)],
                           colors=colors, linewidths=0.7)
    ax.add_collection(wicks)
    # 实体
    ax.bar(idx, [b["c"] - b["o"] for b in bars], width=0.7,
           bottom=[min(b["o"], b["c"]) for b in bars], color=colors, edgecolor=colors)
    ax.set_xlim(-1, len(bars))
    ax.set_ylim(min(b["l"] for b in bars), max(b["h"] for b in bars))
    ax.grid(alpha=0.25)
    ax.set_title(f"{sym} U本位永续 {interval} 蜡烛图（{dates[0]} ~ {dates[-1]}，共 {len(bars)} 根）")
    ax.set_ylabel("价格 (USDT)")

    axv.bar(idx, [b["v"] for b in bars], width=0.7, color=colors)
    axv.set_ylabel("成交量")
    axv.yaxis.set_major_formatter(
        matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1e6:.0f}M"))
    axv.grid(alpha=0.25)

    # RSI(14)
    rsi_x = [i for i, b in zip(idx, bars) if b["rsi"] is not None]
    rsi_y = [b["rsi"] for b in bars if b["rsi"] is not None]
    axr.plot(rsi_x, rsi_y, color="#7b5ea7", linewidth=0.8)
    axr.axhline(70, color="#888888", linewidth=0.6, linestyle="--")
    axr.axhline(30, color="#888888", linewidth=0.6, linestyle="--")
    axr.fill_between(rsi_x, rsi_y, 70, where=[y >= 70 for y in rsi_y],
                     color="#d13438", alpha=0.25, interpolate=True)
    axr.fill_between(rsi_x, rsi_y, 30, where=[y <= 30 for y in rsi_y],
                     color="#1a9e54", alpha=0.25, interpolate=True)
    axr.set_ylim(0, 100)
    axr.set_yticks([0, 25, 50, 75, 100])
    axr.set_ylabel("RSI(14)")
    axr.grid(alpha=0.25)

    # x 轴日期刻度：约 12 个，自动疏密
    step = max(1, len(bars) // 12)
    ticks = idx[::step]
    axr.set_xticks(ticks)
    axr.set_xticklabels([dates[i] for i in ticks], rotation=30, ha="right")

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    print(f"已保存 {out_path}  ({len(bars)} 根, {dates[0]} ~ {dates[-1]})")


def main():
    p = argparse.ArgumentParser(description="K 线 CSV -> 蜡烛图 PNG")
    p.add_argument("csv", nargs="?", default=os.path.join("data", "um_BNBUSDT_1d.csv"))
    p.add_argument("--years", type=float, default=5, help="画最近多少年，默认 5")
    p.add_argument("-o", "--out", default=None, help="输出 PNG 路径")
    args = p.parse_args()
    if args.out is None:
        base = os.path.basename(args.csv).replace(".csv", "")
        args.out = os.path.join("data", f"{base}_{args.years:g}y.png")
    plot(args.csv, args.years, args.out)


if __name__ == "__main__":
    main()
