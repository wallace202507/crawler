#!/usr/bin/env python3
"""把 top20vol CSV 导出为 TradingView 风格交互网页（lightweight-charts）的数据文件。

与 plot_top20vol.py 完全同源：EMA20 用前 2 个月收盘价预热、每币专属色一致。
输出 charts/tv_YYYYMM/：
  meta.js              窗口元数据（币列表/排名/颜色/每周期根数）
  data_<iv>/<SYM>.js   当月 K 线 + 成交量 + EMA20（window["TV_<iv>"][SYM]）
  index.html/app.js    交互图表（需与 lib/ 同目录，见 export 目录）
  注意: lightweight-charts 库文件（lib/）需单独下载一次，见 README。

用法: python export_tv_chart.py --month 2023-01 [--intervals 5m,15m,1h,4h]
"""
import argparse
import csv
import json
import os
from datetime import datetime, timezone

from plot_top20vol import color_of, ema20


def round10(x):
    return round(float(x), 10)


def main():
    ap = argparse.ArgumentParser(description="导出 top20vol 数据为交互网页数据文件")
    ap.add_argument("--month", default="2023-01", help="YYYY-MM")
    ap.add_argument("--intervals", default="5m,15m,1h,4h",
                    help="逗号分隔，如 5m,15m,1h,4h,1d")
    args = ap.parse_args()
    y, m = map(int, args.month.split("-"))
    tag = f"{y:04d}{m:02d}"
    out_root = os.path.join("charts", f"tv_{tag}")
    os.makedirs(out_root, exist_ok=True)

    T0 = datetime(y, m, 1, tzinfo=timezone.utc)
    T1 = (datetime(y + 1, 1, 1, tzinfo=timezone.utc) if m == 12
          else datetime(y, m + 1, 1, tzinfo=timezone.utc))

    intervals = [s.strip() for s in args.intervals.split(",") if s.strip()]
    per_day = {"1d": 1, "4h": 6, "1h": 24, "15m": 96, "5m": 288}

    meta = {"tag": tag, "month": args.month, "intervals": {}}
    for iv in intervals:
        if iv not in per_day:
            raise SystemExit(f"不支持的周期: {iv}")
        data_dir = os.path.join(
            "data", f"top20vol_{tag}" + ("" if iv == "1d" else f"_{iv}"))
        out_dir = os.path.join(out_root, f"data_{iv}")
        os.makedirs(out_dir, exist_ok=True)
        TIME_FMT = "%Y-%m-%d %H:%M" if iv != "1d" else "%Y-%m-%d"
        with open(os.path.join(data_dir, f"ranking_{tag}.csv"),
                  newline="") as f:
            rows = list(csv.reader(f))[1:]
        ranking = [(r[0], i + 1, float(r[1])) for i, r in enumerate(rows)]
        coins_meta = []
        n_bars = 0
        for name, rank, vol in ranking:
            with open(os.path.join(data_dir, f"{name}_{iv}.csv"),
                      newline="") as f:
                rows = list(csv.reader(f))[1:]
            ema_full = ema20([float(r[5]) for r in rows])
            ts, os_, hs, ls, cs, vs, es = [], [], [], [], [], [], []
            for r, e in zip(rows, ema_full):
                t = datetime.strptime(r[1], TIME_FMT).replace(
                    tzinfo=timezone.utc)
                if T0 <= t < T1:
                    ts.append(int(r[0]) // 1000)
                    os_.append(round10(r[2]))
                    hs.append(round10(r[3]))
                    ls.append(round10(r[4]))
                    cs.append(round10(r[5]))
                    vs.append(round(float(r[6]), 2))
                    es.append(round10(e))
            if not ts:
                raise SystemExit(f"{name} {iv} 无当月数据")
            n_bars = len(ts)
            mult = cs[-1] / cs[0]
            payload = {
                "n": name.replace("USDT", ""), "r": rank, "v": round(vol, 0),
                "col": color_of(name), "mult": round(mult, 4),
                "f": cs[0], "last": cs[-1],
                "t": ts, "o": os_, "h": hs, "l": ls, "c": cs,
                "vv": vs, "e": es,
            }
            with open(os.path.join(out_dir, f"{name}.js"), "w",
                      newline="\n") as f:
                f.write(f'window["TV_{iv}"]=window["TV_{iv}"]||{{}};\n')
                f.write(f'window["TV_{iv}"]["{name}"]='
                        f'{json.dumps(payload, separators=(",", ":"))};\n')
            coins_meta.append({"s": name, "n": payload["n"], "r": rank,
                               "v": round(vol, 0), "c": payload["c"],
                               "mult": round(mult, 4)})
            print(f"[{iv}] {rank:>2} {name:<12} {n_bars} 根  ×{mult:.2f}")

        meta["intervals"][iv] = {"perDay": per_day[iv], "coins": coins_meta}

    with open(os.path.join(out_root, "meta.js"), "w", newline="\n") as f:
        f.write("window.TV_META=" + json.dumps(meta, separators=(",", ":"))
                + ";\n")
    print(f"输出 {out_root}/meta.js")


if __name__ == "__main__":
    main()
