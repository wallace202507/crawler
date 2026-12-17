#!/usr/bin/env python3
"""2019-03-01 ~ 12-31 市值前10币种彩色归一化走势对比（对数轴）

每条线以区间内首个收盘价归一为 100，按 2019-12-31 市值名次分配固定颜色
（BTC 墨色加粗置顶；9 色调色板经 dataviz validate_palette.js 校验通过）。
右侧图例含年末倍数；线尾直接标注 BTC + 涨幅前 3。

输出 charts/top30_2019/comparison_201903_201912_top10_color.png
用法: python3 plot_top30_2019_compare_color.py
"""

import csv
import math
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.lines import Line2D
from datetime import datetime, timezone

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

DATA_DIR = os.path.join("data", "top30_2019")
OUT_PNG = os.path.join("charts", "top30_2019",
                       "comparison_201903_201912_top10_color.png")

# 2019-12-31 市值前 10（USDT/USDC 稳定币不纳入，名次与 fetch_top30_2019.py 一致）
RANKS = [
    ("BTCUSDT", 1), ("ETHUSDT", 2), ("XRPUSDT", 3), ("BCHUSDT", 5),
    ("LTCUSDT", 6), ("EOSUSDT", 7), ("BNBUSDT", 8), ("BSVUSDT", 9),
    ("XLMUSDT", 10), ("TRXUSDT", 11),
]

# 固定色序（按市值名次分配；9 色经 validate_palette.js --mode light 全项通过）
BTC_COLOR = "#0b0b0b"
COLORS = {
    "ETHUSDT": "#2a78d6", "XRPUSDT": "#eb6834", "BCHUSDT": "#1baf7a",
    "LTCUSDT": "#eda100", "EOSUSDT": "#e87ba4", "BNBUSDT": "#008300",
    "BSVUSDT": "#6250d6", "XLMUSDT": "#e34948", "TRXUSDT": "#0f9b8e",
}

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"

T0 = datetime(2019, 3, 1, tzinfo=timezone.utc)
T1 = datetime(2019, 12, 31, tzinfo=timezone.utc)


def load_closes(name: str) -> list:
    """返回区间内 [(datetime, close), ...]。"""
    with open(os.path.join(DATA_DIR, f"{name}_1d.csv"), newline="") as f:
        rows = list(csv.reader(f))[1:]
    out = []
    for r in rows:
        t = datetime.strptime(r[1], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if T0 <= t <= T1:
            out.append((t, float(r[5])))
    return out


def main():
    series = {}
    for name, _rank in RANKS:
        pts = load_closes(name)
        if not pts:
            print(f"{name}: 区间内无数据，跳过")
            continue
        base = pts[0][1]
        series[name] = {
            "x": [p[0] for p in pts],
            "y": [p[1] / base * 100 for p in pts],
            "mult": pts[-1][1] / base,
        }

    fig, ax = plt.subplots(figsize=(14, 8))
    ax.set_facecolor(SURFACE)
    ax.tick_params(colors=MUTED, labelsize=8.5)
    for s in ax.spines.values():
        s.set_color(AXIS)
    ax.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=1))

    # 按名次顺序画其余 9 币彩线，BTC 最后加粗置顶
    for name, _rank in RANKS:
        if name == "BTCUSDT":
            continue
        s = series[name]
        ax.plot(s["x"], s["y"], color=COLORS[name], lw=1.3, zorder=3,
                solid_capstyle="round")
    btc = series["BTCUSDT"]
    ax.plot(btc["x"], btc["y"], color=BTC_COLOR, lw=2.8, zorder=5,
            solid_capstyle="round")

    # 100 基准线（稳定币等价水平）
    ax.axhline(100, color=AXIS, lw=0.9, ls=(0, (5, 4)), zorder=2)
    ax.text(mdates.date2num(T0), 102, "100（区间起点）", color=MUTED,
            fontsize=7.5, ha="left", va="bottom")

    ax.set_yscale("log")
    y_min = min(min(s["y"]) for s in series.values())
    y_max = max(max(s["y"]) for s in series.values())
    ax.set_ylim(max(20, y_min * 0.85), y_max * 1.25)
    ax.set_ylabel("归一化指数（对数）", color=INK2, fontsize=9)
    ax.set_title("2019-03 ~ 2019-12 市值前 10 币种走势对比 · 区间首日 = 100",
                 color=INK, fontsize=14, fontweight="bold", pad=12)

    # 线尾直接标注：BTC + 涨幅前 3（过近时向下错开并画引线）
    top3 = sorted(((n, s["mult"]) for n, s in series.items() if n != "BTCUSDT"),
                  key=lambda t: -t[1])[:3]
    labels = [("BTCUSDT", btc["mult"])] + top3
    order = sorted(labels, key=lambda t: -series[t[0]]["y"][-1])
    MIN_GAP = 0.09   # 对数轴约 15px
    placed, prev = [], None
    for n, m in order:
        y_end = series[n]["y"][-1]
        p = math.log10(y_end)
        if prev is not None and prev - p < MIN_GAP:
            p = prev - MIN_GAP
        placed.append((n, m, 10 ** p))
        prev = p
    for n, m, y_lab in placed:
        y_end = series[n]["y"][-1]
        weight = "bold" if n == "BTCUSDT" else "normal"
        if y_lab != y_end:
            ax.plot([mdates.date2num(T1)] * 2, [y_end, y_lab],
                    color=AXIS, lw=0.7, zorder=6, solid_capstyle="round")
        ax.annotate(f"{n.replace('USDT', '')} ×{m:.1f}",
                    xy=(mdates.date2num(T1), y_lab),
                    xytext=(8, 0), textcoords="offset points",
                    color=INK, fontsize=9.5, va="center", fontweight=weight,
                    annotation_clip=False)

    # 右侧图例：按市值名次，各币色块 + 年末倍数
    handles = []
    for name, _rank in RANKS:
        s = series[name]
        color = BTC_COLOR if name == "BTCUSDT" else COLORS[name]
        lw = 2.8 if name == "BTCUSDT" else 1.6
        label = f"{name.replace('USDT', '')}  ×{s['mult']:.2f}"
        handles.append(Line2D([], [], color=color, lw=lw, label=label))
    ax.legend(handles=handles, loc="center left", bbox_to_anchor=(1.008, 0.5),
              fontsize=8.5, frameon=False, labelcolor=INK2, handlelength=1.5,
              handletextpad=0.5)
    fig.subplots_adjust(right=0.80)

    note = ("归一化基准 = 区间内首个收盘价（全部 10 币自 2019-03-01 起）· "
            "USDT/USDC 稳定币不纳入 · 数据：币安镜像 2019 全年真实蜡烛")
    ax.text(0.005, 1.012, note, transform=ax.transAxes, color=INK2, fontsize=8)
    ax.set_xlim(T0, T1)

    fig.savefig(OUT_PNG, dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"输出 {OUT_PNG}，共 {len(series)} 条线")


if __name__ == "__main__":
    main()
