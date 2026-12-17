#!/usr/bin/env python3
"""指定月份币安现货交易量前 20 币种：日线蜡烛图 + EMA20 + 彩色对比 + 网格

单币图：charts/top20vol_YYYYMM/kline/<SYM>_kline.png（20 张）
对比图：charts/top20vol_YYYYMM/comparison_YYYYMM_top20vol_color.png
  （月初收盘 = 100 归一化对数轴；专属色跟币走（与 2023-01/02 图一致），
   无专属色的币灰线复合编码；图例列月交易量；线尾直接标注 BTC + 涨幅前 3）
网格图：charts/top20vol_YYYYMM/grid_YYYYMM_top20vol.png（4×5，实心=收涨 空心=收跌）

EMA20 用该月前 2 个月的收盘价预热（本地 CSV），与全序列数值一致。
数据需先运行 fetch_top20vol.py --month YYYY-MM。

用法: python3 plot_top20vol.py --month 2023-03
"""

import argparse
import csv
import math
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from datetime import datetime, timedelta, timezone

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# 固定色（色跟币走，沿自 2023-01 前10 图；9 色调色板经 validate_palette.js 校验）
BTC_COLOR = "#0b0b0b"
COLORS = {
    "ETHUSDT": "#2a78d6", "MATICUSDT": "#6250d6", "APTUSDT": "#e87ba4",
    "XRPUSDT": "#eb6834", "BNBUSDT": "#008300", "SOLUSDT": "#0f9b8e",
    "DOGEUSDT": "#1baf7a", "FILUSDT": "#e34948", "LTCUSDT": "#eda100",
}
GRAY = "#9a988f"                     # 无专属色的币（新进榜/第 11-20 名）

# 制图规范（仓库惯例）
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
UP, DOWN = "#d13438", "#1a9e54"      # 红涨绿跌（单币图）
EMA_COLOR = "#6250d6"                 # EMA20 线（紫，单币图）
CLOSE_COLOR = "#2a78d6"               # 退化数据的收盘线（蓝）


def ema20(values: list) -> list:
    """EWM span=20 adjust=False，与 pandas 一致。返回与输入等长列表。"""
    alpha = 2 / (20 + 1)
    out, prev = [], None
    for v in values:
        prev = v if prev is None else alpha * v + (1 - alpha) * prev
        out.append(prev)
    return out


def style_axes(ax, tick: int = 7):
    ax.set_facecolor(SURFACE)
    ax.tick_params(colors=MUTED, labelsize=8)
    for s in ax.spines.values():
        s.set_color(AXIS)
    ax.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=tick))


def darker(hexc: str, f: float = 0.55) -> str:
    """同色相的深色变体（网格图 EMA20）。"""
    r, g, b = int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16)
    return f"#{int(r * f):02x}{int(g * f):02x}{int(b * f):02x}"


def color_of(name: str) -> str:
    return BTC_COLOR if name == "BTCUSDT" else COLORS.get(name, GRAY)


def main():
    ap = argparse.ArgumentParser(description="月度交易量前 20 绘图")
    ap.add_argument("--month", required=True, help="YYYY-MM，如 2023-03")
    ap.add_argument("--interval", default="1d",
                    choices=["1d", "4h", "1h", "15m", "5m"],
                    help="K 线周期（默认 1d）")
    args = ap.parse_args()
    y, m = map(int, args.month.split("-"))
    tag = f"{y:04d}{m:02d}"
    label = f"{y:04d}-{m:02d}"
    iv = args.interval
    per_day = {"1d": 1, "4h": 6, "1h": 24, "15m": 96, "5m": 288}[iv]

    DATA_DIR = os.path.join("data", f"top20vol_{tag}" + ("" if iv == "1d"
                            else f"_{iv}"))
    OUT_DIR = os.path.join("charts", f"top20vol_{tag}" + ("" if iv == "1d"
                           else f"_{iv}"))
    OUT_KLINE = os.path.join(OUT_DIR, "kline")
    OUT_CMP = os.path.join(OUT_DIR, f"comparison_{tag}_top20vol_color.png")
    OUT_GRID = os.path.join(OUT_DIR, f"grid_{tag}_top20vol.png")
    TIME_FMT = "%Y-%m-%d %H:%M" if iv != "1d" else "%Y-%m-%d"
    BAR_W = 0.72 / per_day
    WICK_LW = 0.4 if iv != "1d" else 0.7
    WICK_LW_G = 0.3 if iv != "1d" else 0.6
    DAY_TICK = 7 if iv == "1d" else 2
    KIND = ("5m" if iv == "5m" else "15m" if iv == "15m"
            else "1h" if iv == "1h" else "4h" if iv == "4h" else "日线")
    os.makedirs(OUT_KLINE, exist_ok=True)

    T0 = datetime(y, m, 1, tzinfo=timezone.utc)
    if m == 12:
        T1 = datetime(y + 1, 1, 1, tzinfo=timezone.utc)
    else:
        T1 = datetime(y, m + 1, 1, tzinfo=timezone.utc)
    T1 = T1 - timedelta(milliseconds=1)   # 含月末最后一根 K 线
    if m <= 2:
        WARMUP_T0 = datetime(y - 1, m + 10, 1, tzinfo=timezone.utc)
    else:
        WARMUP_T0 = datetime(y, m - 2, 1, tzinfo=timezone.utc)

    with open(os.path.join(DATA_DIR, f"ranking_{tag}.csv"), newline="") as f:
        rows = list(csv.reader(f))[1:]
    ranking = [(r[0], i + 1, float(r[1])) for i, r in enumerate(rows)]

    def load_ohlc(name):
        with open(os.path.join(DATA_DIR, f"{name}_{iv}.csv"), newline="") as f:
            rows = list(csv.reader(f))[1:]
        out = []
        for r in rows:
            t = datetime.strptime(r[1], TIME_FMT).replace(tzinfo=timezone.utc)
            out.append((t, float(r[2]), float(r[3]), float(r[4]), float(r[5])))
        return out

    def month_window(name):
        """返回 (bars_当月, ema_当月, 预热天数)。"""
        bars_full = load_ohlc(name)
        closes_full = [b[4] for b in bars_full]
        seed = [c for _t, _o, _h, _l, c in bars_full if WARMUP_T0 <= _t < T0]
        ema_full = ema20(seed + closes_full)[len(seed):]
        vis = [(i, b) for i, b in enumerate(bars_full) if T0 <= b[0] <= T1]
        i0 = vis[0][0]
        bars = [v[1] for v in vis]
        ema = ema_full[i0:i0 + len(bars)]
        return bars, ema, len(seed)

    series = {}
    for name, rank, vol in ranking:
        bars, ema, n_seed = month_window(name)
        x = mdates.date2num([b[0] for b in bars])
        closes = [b[4] for b in bars]
        real = [b[2] > b[3] for b in bars]
        n_real = sum(real)

        # --- 单币图 ---
        fig_w = 20 if iv == "5m" else 18 if iv == "15m" else 13
        fig, ax = plt.subplots(figsize=(fig_w, 7.5))
        style_axes(ax, DAY_TICK)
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
                                   colors=colors, linewidths=WICK_LW, zorder=4)
            ax.add_collection(wicks)
            ax.bar(xr, [bars[i][4] - bars[i][1] for i in idx], width=BAR_W,
                   bottom=[min(bars[i][1], bars[i][4]) for i in idx],
                   color=colors, edgecolor=colors, zorder=5, linewidth=0)
            data_note = ""
            if n_real < len(bars):
                ax.plot(x, closes, color=CLOSE_COLOR, lw=1.0, zorder=3,
                        solid_capstyle="round")
                data_note = "（部分时段仅收盘价数据，以收盘线衔接）"
        ax.plot(x, ema, color=EMA_COLOR, lw=1.3, zorder=6, label="EMA20")
        ax.set_yscale("log")
        ax.set_ylabel("价格 (USDT，对数)", color=INK2, fontsize=9)
        ax.set_title(f"{name.replace('USDT', '')} {KIND}蜡烛图 + EMA20 · {label}",
                     color=INK, fontsize=14, fontweight="bold", pad=12)
        mult = closes[-1] / closes[0]
        seed_note = (f"（已用前 2 个月 {n_seed} 天预热）" if n_seed
                     else "（无预热，月初值近似）")
        ax.text(0.005, 1.012,
                f"{label}-01 起 ${closes[0]:,.4g}  →  ${closes[-1]:,.4g}"
                f"  ·  区间 ×{mult:.2f}（{m} 月交易量第 {rank} 名，"
                f"${vol / 1e9:,.2f}B）· EMA20{seed_note}{data_note}",
                transform=ax.transAxes, color=INK2, fontsize=8)
        ax.legend(loc="upper left", fontsize=8.5, frameon=False, labelcolor=INK2)
        ax.set_xlim(T0, T1)
        fig.savefig(os.path.join(OUT_KLINE,
                    f"{name.replace('USDT', '')}_kline.png"),
                    dpi=150, bbox_inches="tight", facecolor=SURFACE)
        plt.close(fig)
        print(f"[{rank:>2}] {name:<12} {len(bars)} 根  预热 {n_seed} 天  "
              f"蜡烛 {n_real}/{len(bars)}")

        base = closes[0]
        series[name] = {
            "x": [b[0] for b in bars],
            "y": [c / base * 100 for c in closes],
            "mult": closes[-1] / base,
        }

    # --- 对比图 ---
    fig, ax = plt.subplots(figsize=(14, 8))
    style_axes(ax, DAY_TICK)
    for name, _rank, _vol in ranking:
        if name == "BTCUSDT":
            continue
        s = series[name]
        ax.plot(s["x"], s["y"], color=color_of(name), lw=1.3, zorder=3,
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
    ax.set_title(f"{label} 币安现货交易量前 20 币种走势对比 · 月初收盘 = 100",
                 color=INK, fontsize=14, fontweight="bold", pad=12)

    top3 = sorted(((n, s["mult"]) for n, s in series.items() if n != "BTCUSDT"),
                  key=lambda t: -t[1])[:3]
    labels = [("BTCUSDT", btc["mult"])] + top3
    order = sorted(labels, key=lambda t: -series[t[0]]["y"][-1])
    MIN_GAP = 0.09
    placed, prev = [], None
    for n, mm in order:
        y_end = series[n]["y"][-1]
        p = math.log10(y_end)
        if prev is not None and prev - p < MIN_GAP:
            p = prev - MIN_GAP
        placed.append((n, mm, 10 ** p))
        prev = p
    for n, mm, y_lab in placed:
        y_end = series[n]["y"][-1]
        weight = "bold" if n == "BTCUSDT" else "normal"
        if y_lab != y_end:
            ax.plot([mdates.date2num(T1)] * 2, [y_end, y_lab],
                    color=AXIS, lw=0.7, zorder=6, solid_capstyle="round")
        ax.annotate(f"{n.replace('USDT', '')} ×{mm:.2f}",
                    xy=(mdates.date2num(T1), y_lab),
                    xytext=(8, 0), textcoords="offset points",
                    color=INK, fontsize=9.5, va="center", fontweight=weight,
                    annotation_clip=False)

    handles = []
    for name, rank, vol in ranking:
        s = series[name]
        lw = 2.8 if name == "BTCUSDT" else 1.6
        label = f"{rank:>2}. {name.replace('USDT', '')}  ${vol / 1e9:,.2f}B"
        handles.append(Line2D([], [], color=color_of(name), lw=lw, label=label))
    ax.legend(handles=handles, loc="center left", bbox_to_anchor=(1.008, 0.5),
              fontsize=8, frameon=False, labelcolor=INK2, handlelength=1.5,
              handletextpad=0.5)
    fig.subplots_adjust(right=0.80)
    note = (f"归一化基准 = {label}-01 收盘（晚上市币自上市日）· 排名 = 币安现货 "
            "USDT 对月度 quote 交易量（稳定币不纳入）· 灰线 = 无专属色的币 · "
            "MATIC 现更名 POL，数据取自镜像历史")
    ax.text(0.005, 1.012, note, transform=ax.transAxes, color=INK2, fontsize=8)
    ax.set_xlim(T0, T1)
    fig.savefig(OUT_CMP, dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"输出 {OUT_CMP}")

    # --- 网格图 ---
    fig, axes = plt.subplots(4, 5, figsize=(22, 15), sharex=True)
    fig.subplots_adjust(left=0.045, right=0.975, top=0.92, bottom=0.05,
                        hspace=0.30, wspace=0.14)
    fig.patch.set_facecolor(SURFACE)
    for ax, (name, rank, _vol) in zip(axes.flat, ranking):
        color = color_of(name)
        ema_c = darker(color)
        bars, ema, _ = month_window(name)
        x = mdates.date2num([b[0] for b in bars])
        up = [i for i, b in enumerate(bars) if b[4] >= b[1]]
        down = [i for i, b in enumerate(bars) if b[4] < b[1]]
        ax.set_facecolor(SURFACE)
        ax.tick_params(colors=MUTED, labelsize=6.5)
        for s in ax.spines.values():
            s.set_color(AXIS)
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        wicks = LineCollection([[(x[i], b[3]), (x[i], b[2])]
                                for i, b in enumerate(bars)],
                               colors=[color] * len(bars), linewidths=WICK_LW_G,
                               zorder=4)
        ax.add_collection(wicks)
        for i in up:
            b = bars[i]
            ax.bar(x[i], b[4] - b[1], width=BAR_W, bottom=min(b[1], b[4]),
                   color=color, edgecolor=color, zorder=5, linewidth=0)
        for i in down:
            b = bars[i]
            ax.bar(x[i], b[4] - b[1], width=BAR_W, bottom=min(b[1], b[4]),
                   facecolor=SURFACE, edgecolor=color, lw=0.9, zorder=5)
        ax.plot(x, ema, color=ema_c, lw=1.1, zorder=6, solid_capstyle="round")
        ax.set_yscale("log")
        mult = series[name]["mult"]
        ax.set_title(f"{rank}. {name.replace('USDT', '')}  ×{mult:.2f}",
                     color=INK, fontsize=10.5, fontweight="bold",
                     loc="left", pad=3)
        ax.set_xlim(T0, T1)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
        ax.xaxis.set_major_locator(mdates.DayLocator(interval=DAY_TICK))
    fig.suptitle(f"{label} 币安现货交易量前 20 币种 {KIND} K 线 + EMA20 对比 · "
                 "专属色（实心=收涨 空心=收跌 · 深色细线=EMA20）· 对数轴",
                 color=INK, fontsize=14, fontweight="bold", y=0.975)
    fig.text(0.5, 0.955,
             "排名 = 月度 quote 交易量（稳定币不纳入）· 数据：币安镜像 · "
             "EMA20 已用前 2 个月收盘价预热",
             ha="center", color=INK2, fontsize=8.5)
    fig.savefig(OUT_GRID, dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"输出 {OUT_GRID}")


if __name__ == "__main__":
    main()
