#!/usr/bin/env python3
"""2023-01 市值前10币种（2022-12-31 榜）日线蜡烛图 + EMA20 + 彩色对比

单币图：charts/top30_2023/jan_top10/<SYM>_kline.png（10 张）
对比图：charts/top30_2023/comparison_202301_top10_color.png
  （月初收盘 = 100 归一化对数轴；BTC 墨色加粗，其余 9 币固定色——色跟币走，
   与 2019 前10 彩色版一致的币沿用同色；9 色调色板经 validate_palette.js 校验）

EMA20 用 2022-11-15 ~ 12-31 收盘价预热（本地 data/top30_2022，无网络请求），
并在 2023 完整序列上计算后仅裁剪显示 1 月——与全年版数值一致。

用法: python3 plot_2023jan_top10.py
"""

import csv
import math
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from datetime import datetime, timezone

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

DATA_2023 = os.path.join("data", "top30_2023")
DATA_2022 = os.path.join("data", "top30_2022")
OUT_DIR = os.path.join("charts", "top30_2023")
OUT_KLINE = os.path.join(OUT_DIR, "jan_top10")
OUT_CMP = os.path.join(OUT_DIR, "comparison_202301_top10_color.png")

# 2023 年 1 月当时（2022-12-31）市值前 10，稳定币（USDT/USDC/BUSD）不纳入
RANKS = [
    ("BTCUSDT", 1), ("ETHUSDT", 2), ("BNBUSDT", 5), ("XRPUSDT", 6),
    ("DOGEUSDT", 8), ("ADAUSDT", 9), ("MATICUSDT", 10), ("LTCUSDT", 12),
    ("TRXUSDT", 13), ("DOTUSDT", 14),
]

# 固定色（色跟币走：ETH/XRP/BNB/LTC/TRX 与 2019 前10 彩色版一致；
# 9 色经 dataviz validate_palette.js --mode light 全项通过）
BTC_COLOR = "#0b0b0b"
COLORS = {
    "ETHUSDT": "#2a78d6", "BNBUSDT": "#008300", "XRPUSDT": "#eb6834",
    "DOGEUSDT": "#1baf7a", "ADAUSDT": "#e87ba4", "MATICUSDT": "#6250d6",
    "LTCUSDT": "#eda100", "TRXUSDT": "#0f9b8e", "DOTUSDT": "#e34948",
}

# 制图规范（仓库惯例）
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
UP, DOWN = "#d13438", "#1a9e54"      # 红涨绿跌
EMA_COLOR = "#6250d6"                 # EMA20 线（紫）
CLOSE_COLOR = "#2a78d6"               # 退化数据的收盘线（蓝）

T0 = datetime(2023, 1, 1, tzinfo=timezone.utc)
T1 = datetime(2023, 1, 31, tzinfo=timezone.utc)
WARMUP_T0 = datetime(2022, 11, 15)
WARMUP_T1 = datetime(2022, 12, 31)


def ema20(values: list) -> list:
    """EWM span=20 adjust=False，与 pandas 一致。返回与输入等长列表。"""
    alpha = 2 / (20 + 1)
    out, prev = [], None
    for v in values:
        prev = v if prev is None else alpha * v + (1 - alpha) * prev
        out.append(prev)
    return out


def warmup_closes(name: str) -> list:
    """2022-11-15~12-31 收盘价（本地 data/top30_2022，可能为空）。"""
    path = os.path.join(DATA_2022, f"{name}_1d.csv")
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        rows = list(csv.reader(f))[1:]
    out = []
    for r in rows:
        t = datetime.strptime(r[1], "%Y-%m-%d")
        if WARMUP_T0 <= t <= WARMUP_T1:
            out.append((t, float(r[5])))
    out.sort()
    return [c for _, c in out]


def load_ohlc(name: str) -> list:
    """读 2023 CSV，返回 [(datetime, o, h, l, c), ...]。"""
    with open(os.path.join(DATA_2023, f"{name}_1d.csv"), newline="") as f:
        rows = list(csv.reader(f))[1:]
    out = []
    for r in rows:
        t = datetime.strptime(r[1], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        out.append((t, float(r[2]), float(r[3]), float(r[4]), float(r[5])))
    return out


def style_axes(ax, month_ticks: bool):
    ax.set_facecolor(SURFACE)
    ax.tick_params(colors=MUTED, labelsize=8)
    for s in ax.spines.values():
        s.set_color(AXIS)
    ax.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=7))


def plot_one(name: str, rank: int):
    bars_full = load_ohlc(name)
    if not bars_full:
        print(f"[{rank:>2}] {name}: 无数据，跳过")
        return
    # EMA20：2022-11-15 预热 + 2023 完整序列，再裁到 1 月（与全年版数值一致）
    closes_full = [b[4] for b in bars_full]
    seed = warmup_closes(name)
    ema_full = ema20(seed + closes_full)[len(seed):]

    vis = [(i, b) for i, b in enumerate(bars_full) if T0 <= b[0] <= T1]
    if not vis:
        print(f"[{rank:>2}] {name}: 1 月无数据，跳过")
        return
    i0 = vis[0][0]
    bars = [v[1] for v in vis]
    ema = ema_full[i0:i0 + len(bars)]

    x = mdates.date2num([b[0] for b in bars])
    t_orig = [b[0] for b in bars]
    closes = [b[4] for b in bars]
    real = [b[2] > b[3] for b in bars]
    n_real = sum(real)

    fig, ax = plt.subplots(figsize=(13, 7.5))
    style_axes(ax, True)

    if n_real == 0:
        ax.plot(x, closes, color=CLOSE_COLOR, lw=1.2, zorder=5,
                solid_capstyle="round", label="收盘价")
        data_note = "（数据源仅收盘价，以收盘线代替蜡烛）"
    else:
        idx = [i for i, b in enumerate(bars) if real[i]]
        xr = [x[i] for i in idx]
        colors = [UP if bars[i][4] >= bars[i][1] else DOWN for i in idx]
        wicks = LineCollection([[(x[i], bars[i][3]), (x[i], bars[i][2])]
                                for i in idx],
                               colors=colors, linewidths=0.7, zorder=4)
        ax.add_collection(wicks)
        ax.bar(xr, [bars[i][4] - bars[i][1] for i in idx], width=0.72,
               bottom=[min(bars[i][1], bars[i][4]) for i in idx],
               color=colors, edgecolor=colors, zorder=5)
        data_note = ""
        if n_real < len(bars):
            ax.plot(x, closes, color=CLOSE_COLOR, lw=1.0, zorder=3,
                    solid_capstyle="round")
            data_note = "（部分时段仅收盘价数据，以收盘线衔接）"

    ax.plot(x, ema, color=EMA_COLOR, lw=1.3, zorder=6, label="EMA20")

    ax.set_yscale("log")
    ax.set_ylabel("价格 (USDT，对数)", color=INK2, fontsize=9)
    ax.set_title(f"{name.replace('USDT', '')} 日线蜡烛图 + EMA20 · 2023-01",
                 color=INK, fontsize=14, fontweight="bold", pad=12)
    mult = closes[-1] / closes[0]
    seed_note = (f"（已用 2022-11-15 起 {len(seed)} 天预热）" if seed
                 else "（无预热，月初值近似）")
    ax.text(0.005, 1.012,
            f"2023-01-01 起 ${closes[0]:,.4g}  →  ${closes[-1]:,.4g}"
            f"  ·  区间 ×{mult:.2f}（2022-12-31 市值榜第 {rank} 名）"
            f"· EMA20{seed_note}{data_note}",
            transform=ax.transAxes, color=INK2, fontsize=8)
    ax.legend(loc="upper left", fontsize=8.5, frameon=False, labelcolor=INK2)
    ax.set_xlim(T0, T1)

    fig.savefig(os.path.join(OUT_KLINE, f"{name.replace('USDT', '')}_kline.png"),
                dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"[{rank:>2}] {name:<12} {len(bars)} 根  预热 {len(seed)} 天  蜡烛 {n_real}/{len(bars)}")


def plot_compare(series: dict):
    fig, ax = plt.subplots(figsize=(14, 8))
    style_axes(ax, True)

    for name, _rank in RANKS:
        if name == "BTCUSDT":
            continue
        s = series[name]
        ax.plot(s["x"], s["y"], color=COLORS[name], lw=1.3, zorder=3,
                solid_capstyle="round")
    btc = series["BTCUSDT"]
    ax.plot(btc["x"], btc["y"], color=BTC_COLOR, lw=2.8, zorder=5,
            solid_capstyle="round")

    ax.axhline(100, color=AXIS, lw=0.9, ls=(0, (5, 4)), zorder=2)
    ax.text(mdates.date2num(T0), 102, "100（月初）", color=MUTED,
            fontsize=7.5, ha="left", va="bottom")

    ax.set_yscale("log")
    y_min = min(min(s["y"]) for s in series.values())
    y_max = max(max(s["y"]) for s in series.values())
    ax.set_ylim(max(20, y_min * 0.85), y_max * 1.25)
    ax.set_ylabel("归一化指数（对数）", color=INK2, fontsize=9)
    ax.set_title("2023-01 市值前 10 币种走势对比 · 月初收盘 = 100",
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
        ax.annotate(f"{n.replace('USDT', '')} ×{m:.2f}",
                    xy=(mdates.date2num(T1), y_lab),
                    xytext=(8, 0), textcoords="offset points",
                    color=INK, fontsize=9.5, va="center", fontweight=weight,
                    annotation_clip=False)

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

    note = ("归一化基准 = 2023-01-01 收盘 · 榜单位 2022-12-31 市值，"
            "USDT/USDC/BUSD 稳定币不纳入 · 数据：币安镜像真实蜡烛")
    ax.text(0.005, 1.012, note, transform=ax.transAxes, color=INK2, fontsize=8)
    ax.set_xlim(T0, T1)

    fig.savefig(OUT_CMP, dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"输出 {OUT_CMP}")


def darker(hexc: str, f: float = 0.55) -> str:
    """同色相的深色变体（用于 EMA20，与蜡烛同色系但可区分）。"""
    r, g, b = int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16)
    return f"#{int(r * f):02x}{int(g * f):02x}{int(b * f):02x}"


def plot_grid():
    """一页 2×5 网格：每币一小张 K 线 + EMA20，蜡烛用币专属色。"""
    out_png = os.path.join(OUT_DIR, "jan2023_top10_grid.png")
    fig, axes = plt.subplots(2, 5, figsize=(22, 9.5), sharex=True)
    fig.subplots_adjust(left=0.045, right=0.975, top=0.90, bottom=0.07,
                        hspace=0.30, wspace=0.14)
    fig.patch.set_facecolor(SURFACE)

    for ax, (name, rank) in zip(axes.flat, RANKS):
        color = BTC_COLOR if name == "BTCUSDT" else COLORS[name]
        ema_c = darker(color)

        bars_full = load_ohlc(name)
        closes_full = [b[4] for b in bars_full]
        seed = warmup_closes(name)
        ema_full = ema20(seed + closes_full)[len(seed):]
        vis = [(i, b) for i, b in enumerate(bars_full) if T0 <= b[0] <= T1]
        i0 = vis[0][0]
        bars = [v[1] for v in vis]
        ema = ema_full[i0:i0 + len(bars)]

        x = mdates.date2num([b[0] for b in bars])
        up = [i for i, b in enumerate(bars) if b[4] >= b[1]]
        down = [i for i, b in enumerate(bars) if b[4] < b[1]]

        ax.set_facecolor(SURFACE)
        ax.tick_params(colors=MUTED, labelsize=6.5)
        for s in ax.spines.values():
            s.set_color(AXIS)
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)

        # 影线（专属色）+ 实体（涨=实心 跌=空心）
        wicks = LineCollection([[(x[i], b[3]), (x[i], b[2])]
                                for i, b in enumerate(bars)],
                               colors=[color] * len(bars), linewidths=0.6,
                               zorder=4)
        ax.add_collection(wicks)
        for i in up:
            b = bars[i]
            ax.bar(x[i], b[4] - b[1], width=0.72, bottom=min(b[1], b[4]),
                   color=color, edgecolor=color, zorder=5)
        for i in down:
            b = bars[i]
            ax.bar(x[i], b[4] - b[1], width=0.72, bottom=min(b[1], b[4]),
                   facecolor=SURFACE, edgecolor=color, lw=0.9, zorder=5)

        # EMA20：同色系深色细线
        ax.plot(x, ema, color=ema_c, lw=1.1, zorder=6, solid_capstyle="round")

        ax.set_yscale("log")
        mult = closes_full[i0 + len(bars) - 1] / closes_full[i0]
        ax.set_title(f"{name.replace('USDT', '')}  ×{mult:.2f}",
                     color=INK, fontsize=10.5, fontweight="bold",
                     loc="left", pad=3)
        ax.set_xlim(T0, T1)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
        ax.xaxis.set_major_locator(mdates.DayLocator(interval=7))

    fig.suptitle("2023-01 市值前 10 币种 K 线 + EMA20 对比 · 各币专属色"
                 "（实心=收涨 空心=收跌 · 深色细线=EMA20）· 对数轴",
                 color=INK, fontsize=14, fontweight="bold", y=0.975)
    fig.text(0.5, 0.945,
             "榜单位 2022-12-31 市值（USDT/USDC/BUSD 稳定币不纳入）· "
             "数据：币安镜像真实蜡烛 · EMA20 已用 2022-11-15 起收盘价预热",
             ha="center", color=INK2, fontsize=8.5)

    fig.savefig(out_png, dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"输出 {out_png}")


def main():
    os.makedirs(OUT_KLINE, exist_ok=True)
    series = {}
    for name, rank in RANKS:
        plot_one(name, rank)
        # 对比图数据：归一化（月初收盘 = 100）
        pts = [(t, c) for t, _o, _h, _l, c in load_ohlc(name) if T0 <= t <= T1]
        if pts:
            base = pts[0][1]
            series[name] = {
                "x": [p[0] for p in pts],
                "y": [p[1] / base * 100 for p in pts],
                "mult": pts[-1][1] / base,
            }
    plot_compare(series)
    plot_grid()


if __name__ == "__main__":
    main()
