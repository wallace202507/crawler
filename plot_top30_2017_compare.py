#!/usr/bin/env python3
"""2017-03-01 ~ 12-31 市值前30币种归一化走势对比（对数轴）

每条线以区间内首个收盘价归一为 100：BTC 加粗高亮，其余 29 币细灰线
（复合编码，不逐一着色——晚上市币从上市日起算，起点不一，图注说明）。
2017-08 前为 CoinGecko/DefiLlama 收盘价，08-17 起为币安真实蜡烛收盘。

输出 charts/top30_2017/comparison_201703_201712.png
用法: python3 plot_top30_2017_compare.py
"""

import csv
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.lines import Line2D
from datetime import datetime, timezone

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

DATA_DIR = os.path.join("data", "top30_2017")
OUT_PNG = os.path.join("charts", "top30_2017", "comparison_201703_201712.png")

# 2017-12-31 市值榜（与 fetch_top30_2017.py 一致）
RANKS = [
    ("BTCUSDT", 1), ("XRPUSDT", 2), ("ETHUSDT", 3), ("BCHUSDT", 4),
    ("ADAUSDT", 5), ("LTCUSDT", 6), ("XLMUSDT", 7), ("IOTAUSDT", 8),
    ("XEMUSDT", 9), ("DASHUSDT", 10), ("BTGUSDT", 11), ("XMRUSDT", 12),
    ("EOSUSDT", 13), ("NEOUSDT", 14), ("ICXUSDT", 15), ("QTUMUSDT", 16),
    ("LSKUSDT", 17), ("NANOUSDT", 18), ("XVGUSDT", 19), ("ETCUSDT", 20),
    ("OMGUSDT", 21), ("TRXUSDT", 22), ("ZECUSDT", 23), ("BTSUSDT", 24),
    ("WAVESUSDT", 25), ("BNBUSDT", 26), ("STRATUSDT", 27), ("ARKUSDT", 28),
    ("DGBUSDT", 29), ("DCRUSDT", 30),
]

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
BTC_COLOR = "#0b0b0b"
OTHER_COLOR = "#c2c1b8"

T0 = datetime(2017, 3, 1, tzinfo=timezone.utc)
T1 = datetime(2017, 12, 31, tzinfo=timezone.utc)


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

    # 其余 29 币：细灰线（复合编码）
    for name, s in series.items():
        if name == "BTCUSDT":
            continue
        ax.plot(s["x"], s["y"], color=OTHER_COLOR, lw=0.9, zorder=2,
                solid_capstyle="round")
    # BTC 最后画，加粗置顶
    btc = series["BTCUSDT"]
    ax.plot(btc["x"], btc["y"], color=BTC_COLOR, lw=2.4, zorder=5,
            solid_capstyle="round")

    ax.set_yscale("log")
    ax.set_ylabel("归一化指数（对数）", color=INK2, fontsize=9)
    ax.set_title("2017-03 ~ 2017-12 市值前 30 币种走势对比 · 区间首日 = 100",
                 color=INK, fontsize=14, fontweight="bold", pad=12)

    # 选择性直接标注：BTC + 涨幅前 3（按末端值从高到低排）
    top3 = sorted(((n, s["mult"]) for n, s in series.items() if n != "BTCUSDT"),
                  key=lambda t: -t[1])[:3]
    labels = [("BTCUSDT", btc["mult"])] + top3
    order = sorted(labels, key=lambda t: -series[t[0]]["y"][-1])
    # 对数轴纵向间距过近时向下错开标注，并画引线连回线端
    import math
    MIN_GAP = 0.09   # 约 15px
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
                    color=OTHER_COLOR, lw=0.7, zorder=6, solid_capstyle="round")
        ax.annotate(f"{n.replace('USDT', '')} ×{m:.1f}",
                    xy=(mdates.date2num(T1), y_lab),
                    xytext=(8, 0), textcoords="offset points",
                    color=INK, fontsize=9.5, va="center", fontweight=weight,
                    annotation_clip=False)

    handles = [
        Line2D([0], [0], color=BTC_COLOR, lw=2.4, label="BTC"),
        Line2D([0], [0], color=OTHER_COLOR, lw=0.9, label="其余 29 币"),
    ]
    ax.legend(handles=handles, loc="upper left", fontsize=9, frameon=False,
              labelcolor=INK2)

    note = ("归一化基准 = 区间内首个收盘价（晚上市币从上市日起算，起点不一）；"
            "2017-08 前为 CoinGecko/DefiLlama 收盘价，08-17 起为币安蜡烛收盘")
    ax.text(0.005, 1.012, note, transform=ax.transAxes, color=INK2, fontsize=8)
    ax.set_xlim(T0, T1)

    fig.savefig(OUT_PNG, dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"输出 {OUT_PNG}，共 {len(series)} 条线")


if __name__ == "__main__":
    main()
