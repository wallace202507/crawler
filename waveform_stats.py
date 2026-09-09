#!/usr/bin/env python3
"""BTC/ETH/BNB 现货日K 波形统计 -> Excel

两个口径 × 两窗口（2019-2021 / 2023-2025）：
  1) 单根K线形态分布：方向（阳/阴/十字星）、实体大小（大/中/小）、影线特征
  2) 涨跌与振幅分布：收盘涨跌幅 10 档分桶 + 汇总（上涨/下跌/平盘日占比、均值、振幅等）

数据: data/spot_<SYM>_1d.csv（币安官方现货归档）。根数为脚本从 CSV 统计，
占比为 Excel 公式（随根数联动）。全部口径定义见工作簿内「口径说明」。

用法: python3 waveform_stats.py   # 输出 data/waveform_stats_<YYYYMMDD>.xlsx
"""

import statistics
import sys
from datetime import date, datetime, timezone

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from pattern_stats import load_klines

SYMS = ["BNBUSDT", "BTCUSDT", "ETHUSDT"]
WINDOWS = [("2019-01-01", "2021-12-31", "2019-2021"),
           ("2023-01-01", "2025-12-31", "2023-2025")]

DOJI = 0.3      # 十字星: |实体|/开盘 < 0.3%
BIG_BODY = 3.0  # 大实体 >= 3%，中实体 1%~3%
MID_BODY = 1.0
WICK_MIN = 0.5  # 长影线下限 0.5%（实体≈0 时防止 2 倍实体阈值失效）

BUCKETS = [(-1e9, -10, "≤-10%"), (-10, -5, "-10%~-5%"), (-5, -3, "-5%~-3%"),
           (-3, -1, "-3%~-1%"), (-1, 0, "-1%~0%"), (0, 1, "0%~+1%"),
           (1, 3, "+1%~+3%"), (3, 5, "+3%~+5%"), (5, 10, "+5%~+10%"),
           (10, 1e9, "≥+10%")]

FONT = "Arial"
HDR_FILL = PatternFill("solid", start_color="4472C4")
SUB_FILL = PatternFill("solid", start_color="B4C6E7")
SEC_FILL = PatternFill("solid", start_color="DDEBF7")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center")


def date_of(b):
    return datetime.fromtimestamp(b["t"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def classify(bar):
    """单根K线 -> (方向键, 实体键, 影线键集合)"""
    o, h, l, c = bar["o"], bar["h"], bar["l"], bar["c"]
    body = abs(c - o) / o * 100
    upper = (h - max(o, c)) / o * 100
    lower = (min(o, c) - l) / o * 100
    if body < DOJI:
        d = "doji"
    elif c > o:
        d = "up"
    else:
        d = "dn"
    bd = "big" if body >= BIG_BODY else ("mid" if body >= MID_BODY else "small")
    long_up = upper >= WICK_MIN and (body < 0.1 or upper >= 2 * body)
    long_dn = lower >= WICK_MIN and (body < 0.1 or lower >= 2 * body)
    w = set()
    if long_up:
        w.add("long_up")
    if long_dn:
        w.add("long_dn")
    if long_dn and (c - l) >= 0.5 * (h - l):
        w.add("hammer")
    if long_up and (c - l) < 0.5 * (h - l):
        w.add("shooting")
    if long_up and long_dn:
        w.add("both")
    return d, bd, w


def window_stats(bars, d0, d1):
    """窗口内统计。剔除全序列首根（无前收盘，涨跌幅无定义）。"""
    sel = []
    for i, b in enumerate(bars):
        if i == 0 or not (d0 <= date_of(b) <= d1):
            continue
        ret = (b["c"] / bars[i - 1]["c"] - 1) * 100
        amp = (b["h"] - b["l"]) / b["o"] * 100
        sel.append((b, ret, amp))
    dirs = {"up": 0, "dn": 0, "doji": 0}
    bodies = {"big": 0, "mid": 0, "small": 0}
    wicks = {"long_up": 0, "long_dn": 0, "hammer": 0, "shooting": 0, "both": 0}
    buckets = [0] * len(BUCKETS)
    rets, amps = [], []
    for b, ret, amp in sel:
        d, bd, w = classify(b)
        dirs[d] += 1
        bodies[bd] += 1
        for k in w:
            wicks[k] += 1
        rets.append(ret)
        amps.append(amp)
        for j, (lo, hi, _) in enumerate(BUCKETS):
            if lo <= ret < hi:
                buckets[j] += 1
                break
    n = len(sel)
    assert sum(dirs.values()) == sum(bodies.values()) == sum(buckets) == n
    return {"n": n, "dates": (date_of(sel[0][0]), date_of(sel[-1][0])),
            "dirs": dirs, "bodies": bodies, "wicks": wicks, "buckets": buckets,
            "ret_mean": sum(rets) / n, "ret_med": statistics.median(rets),
            "amp_mean": sum(amps) / n, "max_up": max(rets), "max_dn": min(rets)}


def sheet_header(ws, pairs, title):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(pairs) * 2 + 1)
    c = ws.cell(row=1, column=1, value=title)
    c.font = Font(name=FONT, bold=True, size=12, color="FFFFFF")
    c.fill = HDR_FILL
    c.alignment = CENTER
    ws.cell(row=2, column=1, value="分类")
    for k, (sym, win) in enumerate(pairs):
        col = 2 + k * 2
        ws.merge_cells(start_row=2, start_column=col, end_row=2, end_column=col + 1)
        c = ws.cell(row=2, column=col, value=f"{sym} {win}")
        ws.cell(row=3, column=col, value="根数")
        ws.cell(row=3, column=col + 1, value="占比")
    ws.merge_cells(start_row=2, start_column=1, end_row=3, end_column=1)
    for r in range(2, 4):
        for k in range(len(pairs) * 2 + 1):
            c = ws.cell(row=r, column=k + 1)
            c.font = Font(name=FONT, bold=True, color="FFFFFF")
            c.fill = SUB_FILL
            c.alignment = CENTER
            c.border = BORDER
    ws.freeze_panes = "B4"
    ws.column_dimensions["A"].width = 30


def put_row(ws, r, label, counts, total_row, is_section=False):
    """counts=None 为节标题行；否则写 根数 + 占比公式（=根数/总根数）。"""
    c = ws.cell(row=r, column=1, value=label)
    c.font = Font(name=FONT, bold=is_section)
    if is_section:
        c.fill = SEC_FILL
    c.border = BORDER
    if counts is None:
        return
    for k, v in enumerate(counts):
        col = 2 + k * 2
        ncell = ws.cell(row=r, column=col, value=v)
        ncell.number_format = "#,##0"
        ncell.font = Font(name=FONT)
        ncell.border = BORDER
        pcell = ws.cell(row=r, column=col + 1,
                        value=f"={get_column_letter(col)}{r}/{get_column_letter(col)}${total_row}")
        pcell.number_format = "0.0%"
        pcell.font = Font(name=FONT)
        pcell.border = BORDER


def main():
    results = {}
    for sym in SYMS:
        path = f"data/spot_{sym}_1d.csv"
        bars = load_klines(path)
        for d0, d1, wlabel in WINDOWS:
            results[(sym, wlabel)] = window_stats(bars, d0, d1)

    pairs = [(sym, wlabel) for _, _, wlabel in WINDOWS for sym in SYMS]
    wb = Workbook()

    # ---------- Sheet 1: 形态分布 ----------
    ws = wb.active
    ws.title = "形态分布"
    sheet_header(ws, pairs, "现货日K 单根K线形态分布（2019-2021 / 2023-2025）")
    ns = [results[p]["n"] for p in pairs]
    put_row(ws, 4, "总根数", ns, 4)
    rows = [
        ("section", "方向（互斥，合计 100%）", None),
        ("dirs", "阳线", "up"), ("dirs", "阴线", "dn"), ("dirs", "十字星", "doji"),
        ("section", "实体大小（互斥，合计 100%）", None),
        ("bodies", "大实体 ≥3%", "big"), ("bodies", "中实体 1%~3%", "mid"),
        ("bodies", "小实体 <1%", "small"),
        ("section", "影线特征（互不排斥）", None),
        ("wicks", "长上影", "long_up"), ("wicks", "长下影", "long_dn"),
        ("wicks", "锤头（长下影+收上半部）", "hammer"),
        ("wicks", "流星（长上影+收下半部）", "shooting"),
        ("wicks", "双长影", "both"),
    ]
    r = 5
    for kind, label, key in rows:
        if kind == "section":
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=13)
            put_row(ws, r, label, None, 4, is_section=True)
        else:
            put_row(ws, r, label, [results[p][kind][key] for p in pairs], 4)
        r += 1

    # ---------- Sheet 2: 涨跌振幅分布 ----------
    ws2 = wb.create_sheet("涨跌振幅分布")
    sheet_header(ws2, pairs, "现货日K 涨跌与振幅分布（2019-2021 / 2023-2025）")
    put_row(ws2, 4, "总根数", ns, 4)
    ws2.merge_cells(start_row=5, start_column=1, end_row=5, end_column=13)
    put_row(ws2, 5, "涨跌幅分桶（收盘-收盘）", None, 4, is_section=True)
    for j, (_, _, label) in enumerate(BUCKETS):
        put_row(ws2, 6 + j, label, [results[p]["buckets"][j] for p in pairs], 4)
    # 分桶在 6~15 行（6~10 负、11~15 正）；上涨/下跌日% 引用根数列，平盘日% 引用其上的占比列
    pos = [("上涨日%", "=SUM({c}11:{c}15)/{c}$4", False),
           ("下跌日%", "=SUM({c}6:{c}10)/{c}$4", False),
           ("平盘日%", "=1-{c}16-{c}17", True)]
    for j, (label, f, use_pct_col) in enumerate(pos):
        c = ws2.cell(row=16 + j, column=1, value=label)
        c.font = Font(name=FONT)
        c.border = BORDER
        for k in range(len(pairs)):
            col = 2 + k * 2
            letter = get_column_letter(col + 1 if use_pct_col else col)
            pc = ws2.cell(row=16 + j, column=col + 1, value=f.format(c=letter))
            pc.number_format = "0.0%"
            pc.font = Font(name=FONT)
            pc.border = BORDER
            nc = ws2.cell(row=16 + j, column=col)
            nc.fill = PatternFill("solid", start_color="F2F2F2")
            nc.border = BORDER
    for j, (label, key) in enumerate([("平均涨跌幅%", "ret_mean"), ("涨跌幅中位数%", "ret_med"),
                                       ("平均振幅%", "amp_mean"), ("最大单日涨幅%", "max_up"),
                                       ("最大单日跌幅%", "max_dn")]):
        vals = [results[p][key] for p in pairs]
        r = 19 + j
        c = ws2.cell(row=r, column=1, value=label)
        c.font = Font(name=FONT)
        c.border = BORDER
        for k, v in enumerate(vals):
            col = 2 + k * 2
            pc = ws2.cell(row=r, column=col + 1, value=v)
            pc.number_format = "0.00%"
            pc.font = Font(name=FONT)
            pc.border = BORDER
            nc = ws2.cell(row=r, column=col)
            nc.fill = PatternFill("solid", start_color="F2F2F2")
            nc.border = BORDER

    # ---------- Sheet 3: 口径说明 ----------
    ws3 = wb.create_sheet("口径说明")
    notes = [
        ("现货日K 波形统计口径", ""),
        ("数据源", "data/spot_<SYM>_1d.csv，币安官方现货归档 data.binance.vision，UTC 开盘时间"),
        ("窗口", "2019-01-01 ~ 2021-12-31 与 2023-01-01 ~ 2025-12-31（含首尾日）"),
        ("剔除", "全序列首根K线（无前收盘，涨跌幅无定义）"),
        ("阳线", "收盘 > 开盘，且实体 ≥ 0.3%（非十字星）"),
        ("阴线", "收盘 < 开盘，且实体 ≥ 0.3%（非十字星）"),
        ("十字星", "|收盘-开盘|/开盘 < 0.3%"),
        ("实体大小", "大实体 ≥3% / 中实体 1%~3% / 小实体 <1%（按 |收盘-开盘|/开盘）"),
        ("长上影", "上影 ≥ 0.5% 且（实体 <0.1% 或 上影 ≥ 2×实体）"),
        ("长下影", "下影 ≥ 0.5% 且（实体 <0.1% 或 下影 ≥ 2×实体）"),
        ("锤头", "长下影 且 收盘位于区间上半部（收盘-最低 ≥ 0.5×振幅）"),
        ("流星", "长上影 且 收盘位于区间下半部"),
        ("双长影", "同时满足长上影与长下影"),
        ("涨跌分桶", "收盘-收盘涨跌幅 10 档：≤-10/-10~-5/-5~-3/-3~-1/-1~0/0~+1/+1~+3/+3~+5/+5~+10/≥+10（左闭右开）"),
        ("根数/占比", "根数由脚本从 CSV 统计（外部数据源），占比为 Excel 公式，随根数联动"),
        ("生成", f"waveform_stats.py 生成于 {date.today().isoformat()}"),
    ]
    ws3.column_dimensions["A"].width = 14
    ws3.column_dimensions["B"].width = 90
    for i, (a, b) in enumerate(notes, start=1):
        ca = ws3.cell(row=i, column=1, value=a)
        ca.font = Font(name=FONT, bold=(i == 1))
        cb = ws3.cell(row=i, column=2, value=b)
        cb.font = Font(name=FONT, size=12 if i == 1 else 10)
        cb.alignment = Alignment(wrap_text=True)

    out = f"data/waveform_stats_{date.today().strftime('%Y%m%d')}.xlsx"
    wb.save(out)

    # 控制台摘要
    print(f"已保存 {out}\n")
    for p in pairs:
        s = results[p]
        print(f"{p[0]:<8} {p[1]}  n={s['n']}  {s['dates'][0]} ~ {s['dates'][1]}  "
              f"阳{s['dirs']['up']} 阴{s['dirs']['dn']} 十字{s['dirs']['doji']}  "
              f"大实体{s['bodies']['big']} 长下影{s['wicks']['long_dn']} 锤头{s['wicks']['hammer']}  "
              f"上涨日% {sum(s['buckets'][5:]) / s['n'] * 100:.1f}  均值{s['ret_mean']:+.2f}%")


if __name__ == "__main__":
    main()
