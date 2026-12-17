#!/usr/bin/env python3
"""2021-12-31 市值前30币种 2019-2021 走势对比图

输出 charts/top30_2021/:
  overview_normalized.png   归一化总图（各币自上市日=100，对数坐标，BTC 加粗）
  per_coin/<SYM>_daily.png  每币一张原始价格日线（对数坐标）

用法: python3 plot_top30_2021.py
"""

import csv
import os
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

DATA_DIR = os.path.join("data", "top30_2021")
OUT_DIR = os.path.join("charts", "top30_2021")

# 2021-12-31 市值榜名次（剔除稳定币与 WBTC），决定图例顺序与颜色分配
RANKS = [
    ("BTCUSDT", 1), ("ETHUSDT", 2), ("BNBUSDT", 3), ("SOLUSDT", 5),
    ("ADAUSDT", 6), ("XRPUSDT", 8), ("LUNAUSDT", 9), ("DOTUSDT", 10),
    ("AVAXUSDT", 11), ("DOGEUSDT", 12), ("SHIBUSDT", 13), ("MATICUSDT", 14),
    ("CROUSDT", 15), ("ALGOUSDT", 18), ("LTCUSDT", 19), ("UNIUSDT", 20),
    ("LINKUSDT", 22), ("NEARUSDT", 24), ("BCHUSDT", 25), ("TRXUSDT", 26),
    ("XLMUSDT", 27), ("ATOMUSDT", 28), ("FILUSDT", 29), ("FTMUSDT", 30),
    ("AXSUSDT", 30),
]

# 制图规范（dataviz 参考调色板，light 模式）
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
CAT8 = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100",
        "#e87ba4", "#008300", "#6250d6", "#e34948"]


def load(symbol: str) -> list:
    """读 CSV，返回 [(datetime, close), ...]，按时间升序。"""
    with open(os.path.join(DATA_DIR, f"{symbol}_1d.csv"), newline="") as f:
        rows = list(csv.reader(f))[1:]
    out = []
    for r in rows:
        t = datetime.strptime(r[1], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        out.append((t, float(r[5])))
    return out


def style_axes(ax):
    ax.set_facecolor(SURFACE)
    ax.tick_params(colors=MUTED, labelsize=8)
    for s in ax.spines.values():
        s.set_color(AXIS)
    ax.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)


def date_ticks(ax, series_len):
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=10))
    for lbl in ax.get_xticklabels():
        lbl.set_rotation(0)


def overview(series: dict):
    fig, ax = plt.subplots(figsize=(20, 11))
    style_axes(ax)

    # 各币自上市日 close=100 归一化
    for sym, rows in series.items():
        base = rows[0][1]
        x = [r[0] for r in rows]
        y = [r[1] / base * 100 for r in rows]
        if sym == "BTCUSDT":
            ax.plot(x, y, color=INK, lw=2.6, zorder=30, solid_capstyle="round")
        else:
            color = CAT8[next(i for i, (s, _) in enumerate(RANKS) if s == sym) % 8]
            ax.plot(x, y, color=color, lw=1.1, zorder=5, solid_capstyle="round")

    # 100 基准线（稳定币等价线）
    ax.axhline(100, color=AXIS, lw=0.9, ls=(0, (5, 4)), zorder=2)
    ax.text(series["BTCUSDT"][-1][0], 103, "100（稳定币水平）", color=MUTED,
            fontsize=7.5, ha="right", va="bottom")

    mult = {s: rows[-1][1] / rows[0][1] for s, rows in series.items()}
    ymax = max(max(r[1] / rows[0][1] * 100 for r in rows)
               for rows in series.values())
    ax.set_yscale("log")
    ax.set_ylim(60, ymax * 1.6)
    ax.set_yticks([100, 300, 1000, 3000, 10000, 30000, 100000])
    ax.set_yticklabels(["100", "300", "1,000", "3,000", "10,000", "30,000",
                        "100,000"])
    ax.set_xlim(datetime(2019, 1, 1, tzinfo=timezone.utc),
                datetime(2021, 12, 31, tzinfo=timezone.utc))
    ax.set_ylabel("归一化价格（上市首日 = 100，对数）", color=INK2, fontsize=9)

    # 前三名线尾直接标注
    top3 = sorted(mult, key=mult.get, reverse=True)[:3]
    for sym in top3:
        rows = series[sym]
        ax.text(rows[-1][0], rows[-1][1] / rows[0][1] * 100,
                f"  {sym.replace('USDT', '')} ×{mult[sym]:.0f}", color=INK2,
                fontsize=7.5, va="center", zorder=40)

    ax.set_title("BTC 与 2021-12-31 市值前 30 币种 2019–2021 走势对比",
                 color=INK, fontsize=15, fontweight="bold", pad=14)
    ax.text(0.005, 1.012,
            "各币自币安/Gate.io 上市首日收盘价=100 起算 · 对数坐标 · "
            "USDT/USDC/BUSD/UST/DAI（稳定币）与 WBTC（1:1 跟随 BTC）未纳入 · "
            "数据：data-api.binance.vision / Gate.io",
            transform=ax.transAxes, color=INK2, fontsize=8.5)

    # 右侧图例：按市值名次排序，两列，标注终点倍数
    import matplotlib.lines as mlines
    handles = []
    for sym, rank in RANKS:
        if sym not in series:
            continue
        rows = series[sym]
        mult = rows[-1][1] / rows[0][1]
        color = INK if sym == "BTCUSDT" else CAT8[
            next(i for i, (s, _) in enumerate(RANKS) if s == sym) % 8]
        lw = 2.6 if sym == "BTCUSDT" else 1.6
        label = f"{sym.replace('USDT', '')}  ×{mult:.1f}"
        handles.append(mlines.Line2D([], [], color=color, lw=lw, label=label))
    leg = ax.legend(handles=handles, loc="center left",
                    bbox_to_anchor=(1.008, 0.5), ncol=2, fontsize=7.5,
                    frameon=False, labelcolor=INK2,
                    handlelength=1.5, columnspacing=1.2, handletextpad=0.5)
    fig.subplots_adjust(right=0.78)

    date_ticks(ax, None)
    os.makedirs(OUT_DIR, exist_ok=True)
    fig.savefig(os.path.join(OUT_DIR, "overview_normalized.png"),
                dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print("已保存 overview_normalized.png")


def per_coin(series: dict):
    out_dir = os.path.join(OUT_DIR, "per_coin")
    os.makedirs(out_dir, exist_ok=True)
    for sym, rank in RANKS:
        if sym not in series:
            continue
        rows = series[sym]
        x = [r[0] for r in rows]
        y = [r[1] for r in rows]
        fig, ax = plt.subplots(figsize=(12, 7))
        style_axes(ax)
        ax.plot(x, y, color=CAT8[0], lw=1.2, solid_capstyle="round", zorder=5)

        # 最高收盘价标记
        i_max = max(range(len(y)), key=lambda i: y[i])
        ax.scatter([x[i_max]], [y[i_max]], s=18, color=CAT8[0], zorder=6)
        ax.text(x[i_max], y[i_max] * 1.15, f"最高 {y[i_max]:,.4g}",
                color=INK2, fontsize=8, ha="center")

        ax.set_yscale("log")
        ax.set_ylabel("价格 (USDT，对数)", color=INK2, fontsize=9)
        name = sym.replace("USDT", "")
        ax.set_title(f"{name} 日线 · 2019-01-01 ~ 2021-12-31",
                     color=INK, fontsize=14, fontweight="bold", pad=12)
        mult = y[-1] / y[0]
        ax.text(0.005, 1.012,
                f"上市 {x[0]:%Y-%m-%d}  ${y[0]:,.4g}  →  {x[-1]:%Y-%m-%d}  "
                f"${y[-1]:,.4g}  ·  区间 ×{mult:.1f}"
                f"（市值榜第 {rank} 名）",
                transform=ax.transAxes, color=INK2, fontsize=8.5)
        date_ticks(ax, None)
        fig.savefig(os.path.join(out_dir, f"{name}_daily.png"),
                    dpi=150, bbox_inches="tight", facecolor=SURFACE)
        plt.close(fig)
    print(f"已保存 {len(RANKS)} 张分币图 -> {out_dir}")


def main():
    series = {sym: load(sym) for sym, _ in RANKS
              if os.path.exists(os.path.join(DATA_DIR, f"{sym}_1d.csv"))}
    if not series:
        print("无数据，先运行 fetch_top30_klines.py")
        return
    overview(series)
    per_coin(series)


if __name__ == "__main__":
    main()
