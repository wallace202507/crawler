#!/usr/bin/env python3
"""2023-12-31 市值前30币种 2023 年日线蜡烛图 + EMA20

输出 charts/top30_2023/kline/<SYM>_kline.png（26 张，BTC 在内）
归一化总对比图沿用 plot_top30_2023.py 的 overview_normalized.png，本脚本不重复生成。

EMA20 用 2022-11-15 起的收盘价预热（种子），避免年初 EMA 失真：
  币安镜像预热  23 个币
  Gate.io 预热  LEO/OKB（币安无此币种）
  DefiLlama 预热 TON（币安 2024-08 才上市，2022 无数据）

TON 全年仅收盘价（DefiLlama，OHLC 退化），其图自动以收盘线代替蜡烛并注明。

用法: python3 plot_top30_2023_kline.py
"""

import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.collections import LineCollection

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

DATA_DIR = os.path.join("data", "top30_2023")
OUT_DIR = os.path.join("charts", "top30_2023", "kline")
REST_BASE = "https://data-api.binance.vision"
GATE_BASE = "https://api.gateio.ws"
DEFLI_BASE = "https://coins.llama.fi"
STEP_MS = 86400000

T0 = datetime(2023, 1, 1, tzinfo=timezone.utc)
T1 = datetime(2023, 12, 31, tzinfo=timezone.utc)
WARMUP_START_MS = 1668470400000   # 2022-11-15T00:00:00Z
WARMUP_END_MS = 1672531199999     # 2022-12-31T23:59:59Z

# 2023-12-31 市值榜（与 fetch/plot 2023 脚本一致）
RANKS = [
    ("BTCUSDT", 1), ("ETHUSDT", 2), ("BNBUSDT", 4), ("SOLUSDT", 5),
    ("XRPUSDT", 6), ("ADAUSDT", 8), ("AVAXUSDT", 9), ("DOGEUSDT", 10),
    ("TRXUSDT", 11), ("DOTUSDT", 12), ("LINKUSDT", 13), ("MATICUSDT", 14),
    ("TONUSDT", 15), ("SHIBUSDT", 16), ("LTCUSDT", 18), ("ICPUSDT", 19),
    ("BCHUSDT", 20), ("UNIUSDT", 21), ("ATOMUSDT", 22), ("XLMUSDT", 23),
    ("NEARUSDT", 24), ("LEOUSDT", 25), ("INJUSDT", 26), ("OKBUSDT", 27),
    ("OPUSDT", 28), ("FILUSDT", 29),
]

# 预热源：镜像交易对（2022 有数据）
MIRROR_WARMUP = {
    "BTCUSDT": "BTCUSDT", "ETHUSDT": "ETHUSDT", "BNBUSDT": "BNBUSDT",
    "SOLUSDT": "SOLUSDT", "XRPUSDT": "XRPUSDT", "ADAUSDT": "ADAUSDT",
    "AVAXUSDT": "AVAXUSDT", "DOGEUSDT": "DOGEUSDT", "TRXUSDT": "TRXUSDT",
    "DOTUSDT": "DOTUSDT", "LINKUSDT": "LINKUSDT", "MATICUSDT": "MATICUSDT",
    "SHIBUSDT": "SHIBUSDT", "LTCUSDT": "LTCUSDT", "ICPUSDT": "ICPUSDT",
    "BCHUSDT": "BCHUSDT", "UNIUSDT": "UNIUSDT", "ATOMUSDT": "ATOMUSDT",
    "XLMUSDT": "XLMUSDT", "NEARUSDT": "NEARUSDT", "INJUSDT": "INJUSDT",
    "OPUSDT": "OPUSDT", "FILUSDT": "FILUSDT",
}
# 预热源：Gate.io（币安无此币种）
GATE_WARMUP = {"LEOUSDT": "LEO_USDT", "OKBUSDT": "OKB_USDT"}
# 预热源：DefiLlama（镜像 2022 无数据）
DEFLI_WARMUP = {"TONUSDT": "coingecko:the-open-network"}

# 制图规范
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
UP, DOWN = "#d13438", "#1a9e54"      # 红涨绿跌（仓库惯例）
EMA_COLOR = "#6250d6"                 # EMA20 线（紫）
CLOSE_COLOR = "#2a78d6"               # 退化数据的收盘线（蓝）


def http_json(url: str) -> list:
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def warmup_closes(name: str) -> list:
    """返回 2022-11-15~12-31 的预热收盘价列表（可能为空）。"""
    if name in MIRROR_WARMUP:
        sym = MIRROR_WARMUP[name]
        url = (f"{REST_BASE}/api/v3/klines?symbol={sym}&interval=1d"
               f"&startTime={WARMUP_START_MS}&limit=100")
        rows = http_json(url)
        return [float(r[4]) for r in rows
                if WARMUP_START_MS <= r[0] <= WARMUP_END_MS]
    if name in GATE_WARMUP:
        pair = GATE_WARMUP[name]
        url = (f"{GATE_BASE}/api/v4/spot/candlesticks?currency_pair={pair}"
               f"&interval=1d&from={WARMUP_START_MS // 1000}"
               f"&to={WARMUP_END_MS // 1000}")
        raw = http_json(url)
        if not isinstance(raw, list):
            return []
        out = [(int(r[0]) * 1000, float(r[2])) for r in raw]   # close = r[2]
        out.sort()
        return [p for _, p in out]
    if name in DEFLI_WARMUP:
        cid = DEFLI_WARMUP[name]
        url = (f"{DEFLI_BASE}/chart/{cid}?start={WARMUP_START_MS // 1000}"
               f"&span=47&period=1d")
        try:
            raw = http_json(url)
            prices = raw["coins"][cid]["prices"]
        except (KeyError, TypeError):
            return []          # 该 id 无预热数据 → 冷启动
        out = []
        for p in prices:
            t = p["timestamp"] * 1000
            if WARMUP_START_MS <= t <= WARMUP_END_MS:
                out.append((t, p["price"]))
        out.sort()
        return [p for _, p in out]
    return []


def ema20(values: list) -> list:
    """EWM span=20 adjust=False，与 pandas 一致。返回与输入等长列表。"""
    alpha = 2 / (20 + 1)
    out, prev = [], None
    for v in values:
        prev = v if prev is None else alpha * v + (1 - alpha) * prev
        out.append(prev)
    return out


def load_ohlc(name: str) -> list:
    """读 CSV，返回 [(datetime, o, h, l, c), ...]。"""
    with open(os.path.join(DATA_DIR, f"{name}_1d.csv"), newline="") as f:
        rows = list(csv.reader(f))[1:]
    out = []
    for r in rows:
        t = datetime.strptime(r[1], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        out.append((t, float(r[2]), float(r[3]), float(r[4]), float(r[5])))
    return out


def style_axes(ax):
    ax.set_facecolor(SURFACE)
    ax.tick_params(colors=MUTED, labelsize=8)
    for s in ax.spines.values():
        s.set_color(AXIS)
    ax.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))


def plot_one(name: str, rank: int):
    bars = load_ohlc(name)
    if not bars:
        print(f"[{rank:>2}] {name}: 无数据，跳过")
        return
    # 蜡烛与 EMA 统一用 matplotlib 日期坐标（整数索引会与日期 xlim 冲突）
    x = mdates.date2num([b[0] for b in bars])
    t_orig = [b[0] for b in bars]
    closes = [b[4] for b in bars]

    # EMA20：2022-11-15 预热 + 2023 全年
    seed = warmup_closes(name)
    ema_full = ema20(seed + closes)
    ema = ema_full[len(seed):]
    seed_note = (f"（已用 2022-11-15 起 {len(seed)} 天预热）" if seed
                 else "（无预热，年初值近似）")

    real = [b[2] > b[3] for b in bars]   # high > low 视为真实蜡烛
    n_real = sum(real)

    fig, ax = plt.subplots(figsize=(13, 7.5))
    style_axes(ax)

    if n_real == 0:
        # 仅收盘价数据：收盘线代替蜡烛
        ax.plot(x, closes, color=CLOSE_COLOR, lw=1.2, zorder=5,
                solid_capstyle="round", label="收盘价")
        data_note = "（数据源仅收盘价，以收盘线代替蜡烛）"
    else:
        # 蜡烛（真实 OHLC 行，x 用 date2num 值）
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
            # 退化段用收盘线衔接
            ax.plot(x, closes, color=CLOSE_COLOR, lw=1.0, zorder=3,
                    solid_capstyle="round")
            data_note = "（部分时段仅收盘价数据，以收盘线衔接）"

    ax.plot(x, ema, color=EMA_COLOR, lw=1.3, zorder=6, label="EMA20")

    ax.set_yscale("log")
    ax.set_ylabel("价格 (USDT，对数)", color=INK2, fontsize=9)
    ax.set_title(f"{name.replace('USDT', '')} 日线蜡烛图 + EMA20 · 2023",
                 color=INK, fontsize=14, fontweight="bold", pad=12)
    mult = closes[-1] / closes[0]
    start_note = (f"上市 {t_orig[0]:%Y-%m-%d}  " if t_orig[0] > T0 else "2023 年初  ")
    ax.text(0.005, 1.012,
            f"{start_note}${closes[0]:,.4g}  →  ${closes[-1]:,.4g}"
            f"  ·  年内 ×{mult:.2f}（市值榜第 {rank} 名）· EMA20{seed_note}"
            f"{data_note}",
            transform=ax.transAxes, color=INK2, fontsize=8)
    ax.legend(loc="upper left", fontsize=8.5, frameon=False, labelcolor=INK2)
    ax.set_xlim(T0, T1)

    fig.savefig(os.path.join(OUT_DIR, f"{name.replace('USDT', '')}_kline.png"),
                dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"[{rank:>2}] {name:<12} {len(bars):>3} 根  预热 {len(seed):>2} 天  蜡烛 {n_real}/{len(bars)}")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    print(f"输出 {OUT_DIR}，共 {len(RANKS)} 个币种")
    for name, rank in RANKS:
        try:
            plot_one(name, rank)
        except Exception as e:
            print(f"[{rank:>2}] {name}: 失败 {e}")


if __name__ == "__main__":
    main()
