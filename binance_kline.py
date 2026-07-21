#!/usr/bin/env python3
"""Binance 现货 K 线自动获取脚本（纯标准库，无第三方依赖）

功能：
  backfill  通过 REST API 分页回填历史 K 线，写入 CSV
  stream    通过 WebSocket 实时订阅，K 线收盘后追加写入 CSV
  both      先 backfill 再 stream（默认）

每根收盘 K 线计算 RSI(14)（Wilder 平滑，基于收盘价）和 OBV 能量潮（基于收盘价方向
累计成交量），分别写入 CSV 的 rsi14、obv 列。

本环境无法直连 api.binance.com，故默认使用币安公开行情镜像域名：
  REST: https://data-api.binance.vision   WebSocket: wss://data-stream.binance.vision:443
（数据与 api.binance.com 完全一致；若你的网络可直连官方域名，改下面两个常量即可）

用法示例：
  python3 binance_kline.py                          # BTCUSDT 1h，回填+实时
  python3 binance_kline.py -s ETHUSDT -i 1m         # 切换交易对/周期
  python3 binance_kline.py backfill --start 2025-01-01
  python3 binance_kline.py stream
"""

import argparse
import base64
import csv
import hashlib
import json
import os
import socket
import ssl
import struct
import sys
import time
import urllib.request
from datetime import datetime, timezone

# ---------------------------------------------------------------- 配置
REST_BASE = "https://data-api.binance.vision"   # 可直连时改为 https://api.binance.com
WS_BASE = "wss://data-stream.binance.vision:443/ws"  # 可直连时改为 wss://stream.binance.com:9443/ws

INTERVAL_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
    "1h": 3_600_000, "2h": 7_200_000, "4h": 14_400_000, "6h": 21_600_000,
    "8h": 28_800_000, "12h": 43_200_000,
    "1d": 86_400_000, "3d": 259_200_000, "1w": 604_800_000,
}

CSV_HEADER = ["open_time_ms", "open_time", "open", "high", "low", "close", "volume",
              "close_time_ms", "close_time", "quote_volume", "trades", "taker_buy_volume",
              "rsi14", "obv"]
RSI_PERIOD = 14


def fmt_time(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------- CSV 读写
def last_open_time(csv_path: str):
    """返回 CSV 中最后一根 K 线的 open_time_ms；文件不存在/为空返回 None。"""
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        return None
    with open(csv_path, "r", newline="") as f:
        last = None
        for row in csv.reader(f):
            last = row
        if last and last[0].isdigit():
            return int(last[0])
    return None


def read_close_vols(csv_path: str) -> list:
    """读出 CSV 中全部 (收盘价, 成交量) 元组，用于计算 RSI/OBV。"""
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        return []
    with open(csv_path, "r", newline="") as f:
        return [(float(row[5]), float(row[6])) for row in csv.reader(f)
                if row and row[0].isdigit()]


def rsi_series(closes: list, period: int = RSI_PERIOD) -> list:
    """Wilder 平滑 RSI，返回与 closes 等长的列表，前 period 个为 None。"""
    n = len(closes)
    out = [None] * n
    if n <= period:
        return out
    avg_gain = avg_loss = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        avg_gain += max(d, 0) / period
        avg_loss += max(-d, 0) / period
    out[period] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    for i in range(period + 1, n):
        d = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(d, 0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-d, 0)) / period
        out[i] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    return out


def obv_series(closes: list, volumes: list) -> list:
    """OBV 能量潮：收盘涨加量、跌减量、平不变，首日从 0 起。"""
    out = [0.0] * len(closes)
    for i in range(1, len(closes)):
        if closes[i] > closes[i - 1]:
            out[i] = out[i - 1] + volumes[i]
        elif closes[i] < closes[i - 1]:
            out[i] = out[i - 1] - volumes[i]
        else:
            out[i] = out[i - 1]
    return out


def ensure_indicator_columns(csv_path: str):
    """旧格式 CSV 缺 rsi14/obv 列时，按已有收盘价和成交量补算并整文件改写。"""
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        return
    with open(csv_path, "r", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return
    missing = [c for c in ("rsi14", "obv") if c not in rows[0]]
    if not missing:
        return
    data = [r for r in rows[1:] if r and r[0].isdigit()]
    closes = [float(r[5]) for r in data]
    volumes = [float(r[6]) for r in data]
    rsis = rsi_series(closes) if "rsi14" in missing else [None] * len(data)
    obvs = obv_series(closes, volumes) if "obv" in missing else [None] * len(data)
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for r, rsi, obv in zip(data, rsis, obvs):
            if "rsi14" in missing:
                r = r + ["" if rsi is None else f"{rsi:.2f}"]
            if "obv" in missing:
                r = r + [f"{obv:.2f}"]
            w.writerow(r)
    print(f"[csv] 已为 {csv_path} 补充 {'/'.join(missing)} 列（{len(data)} 行）")


def append_kline(csv_path: str, k: dict, rsi=None, obv=None):
    """把一根 K 线（统一 dict 格式）追加到 CSV，rsi/obv 可空。"""
    new_file = not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0
    os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
    with open(csv_path, "a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(CSV_HEADER)
        w.writerow([k["t"], fmt_time(k["t"]), k["o"], k["h"], k["l"], k["c"], k["v"],
                    k["T"], fmt_time(k["T"]), k["q"], k["n"], k["V"],
                    "" if rsi is None else f"{rsi:.2f}",
                    "" if obv is None else f"{obv:.2f}"])


# ---------------------------------------------------------------- REST 回填
def fetch_klines_rest(symbol: str, interval: str, start_ms: int, limit: int = 1000) -> list:
    """GET /api/v3/klines，返回统一 dict 格式的 K 线列表。带简单重试。"""
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval={interval}"
           f"&startTime={start_ms}&limit={limit}")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=15) as resp:
                raw = json.loads(resp.read().decode())
            return [{"t": r[0], "o": r[1], "h": r[2], "l": r[3], "c": r[4], "v": r[5],
                     "T": r[6], "q": r[7], "n": r[8], "V": r[9]} for r in raw]
        except Exception as e:
            if attempt == 2:
                raise
            print(f"[REST] 请求失败({e})，{2 * (attempt + 1)}s 后重试...")
            time.sleep(2 * (attempt + 1))


def backfill(symbol: str, interval: str, csv_path: str, start_ms=None) -> int:
    """回填历史 K 线（只写已收盘的）。返回写入条数。"""
    step = INTERVAL_MS[interval]
    last = last_open_time(csv_path)
    if last is not None:
        start = last + step          # 增量：从最后一根之后继续
    elif start_ms is not None:
        start = start_ms             # 指定起点
    else:
        start = now_ms() - 1000 * step  # 默认拉最近 1000 根

    total = 0
    while True:
        batch = fetch_klines_rest(symbol, interval, start)
        # 过滤掉尚未收盘的（最后一根可能还在走）
        closed = [k for k in batch if k["T"] < now_ms()]
        prior = read_close_vols(csv_path)        # 已有收盘价/量作为指标历史
        closes_all = [c for c, _ in prior] + [float(k["c"]) for k in closed]
        vols_all = [v for _, v in prior] + [float(k["v"]) for k in closed]
        rsis = rsi_series(closes_all)[len(prior):]
        obvs = obv_series(closes_all, vols_all)[len(prior):]
        for k, rsi, obv in zip(closed, rsis, obvs):
            append_kline(csv_path, k, rsi, obv)
        total += len(closed)
        print(f"[backfill] {symbol} {interval} 已写入 {total} 条，"
              f"最新: {fmt_time(closed[-1]['t']) if closed else '-'}")
        if len(batch) < 1000:        # 不足一页说明已追到最新
            break
        start = batch[-1]["t"] + step
    return total


# ---------------------------------------------------------------- WebSocket（最小 RFC6455 客户端）
class WsClient:
    def __init__(self, url: str, timeout: int = 75, data_timeout: int = 180):
        assert url.startswith("wss://")
        rest = url[len("wss://"):]
        hostport, _, path = rest.partition("/")
        self.host, _, port = hostport.partition(":")
        self.port = int(port) if port else 443
        self.path = "/" + path
        self.timeout = timeout
        self.data_timeout = data_timeout
        self.sock = None

    def connect(self):
        raw = socket.create_connection((self.host, self.port), timeout=15)
        ctx = ssl.create_default_context()
        self.sock = ctx.wrap_socket(raw, server_hostname=self.host)
        self.sock.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {self.path} HTTP/1.1\r\n"
               f"Host: {self.host}:{self.port}\r\n"
               "Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("握手失败：连接被关闭")
            resp += chunk
        status_line = resp.split(b"\r\n", 1)[0]
        if b" 101" not in status_line:
            raise ConnectionError(f"握手失败: {status_line!r}")
        expect = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if expect not in resp:
            raise ConnectionError("握手失败：Sec-WebSocket-Accept 校验不通过")

    def _read_exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("连接被远端关闭")
            buf += chunk
        return buf

    def _send_frame(self, opcode: int, payload: bytes = b""):
        """客户端帧必须掩码。"""
        header = bytearray([0x80 | opcode])
        ln = len(payload)
        if ln < 126:
            header.append(0x80 | ln)
        elif ln < 65536:
            header.append(0x80 | 126)
            header += struct.pack("!H", ln)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", ln)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv_text(self):
        """返回一条完整文本消息；收到 close 返回 None。
        应用层看门狗：超过 data_timeout 秒没有任何数据帧（ping/pong 不算），
        视为"连接活着但数据停滞"，抛异常让上层重连。"""
        fragments = []
        last_data = time.monotonic()
        while True:
            b1, b2 = self._read_exact(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            masked, ln = b2 & 0x80, b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._read_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else None
            payload = self._read_exact(ln) if ln else b""
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

            if opcode == 0x9:                    # ping -> pong
                self._send_frame(0xA, payload)
            elif opcode == 0xA:                  # pong，忽略
                pass
            elif opcode == 0x8:                  # close
                try:
                    self._send_frame(0x8)
                except OSError:
                    pass
                return None
            else:                                # text/binary/continuation
                fragments.append(payload)
                last_data = time.monotonic()
                if fin:
                    return b"".join(fragments).decode("utf-8")
            if time.monotonic() - last_data > self.data_timeout:
                raise ConnectionError(f"超过 {self.data_timeout}s 无数据帧，主动重连")

    def close(self):
        try:
            if self.sock:
                self._send_frame(0x8)
                self.sock.close()
        except OSError:
            pass
        self.sock = None


# ---------------------------------------------------------------- 实时流
def stream(symbol: str, interval: str, csv_path: str):
    """订阅 kline 流：打印进行中的 K 线，收盘后写入 CSV。断线自动补缺口并重连。"""
    step = INTERVAL_MS[interval]
    url = f"{WS_BASE}/{symbol.lower()}@kline_{interval}"
    backoff = 5
    while True:
        try:
            # 重连前先用 REST 补齐断线期间可能错过的已收盘 K 线
            last = last_open_time(csv_path)
            if last is not None and last + step < now_ms() - step:
                print("[stream] 检查并补齐缺口...")
                backfill(symbol, interval, csv_path)

            ws = WsClient(url)
            ws.connect()
            print(f"[stream] 已连接 {url}，等待 {symbol} {interval} K 线推送...")
            backoff = 5
            while True:
                msg = ws.recv_text()
                if msg is None:
                    raise ConnectionError("收到 close 帧")
                k = json.loads(msg).get("k")
                if not k:
                    continue
                if k["x"]:                       # x=True 表示该 K 线已收盘
                    last = last_open_time(csv_path)
                    if last is not None and k["t"] > last + step:
                        # 中间漏了已收盘的 K 线（如订阅生效前的收盘事件），先回填补齐
                        print(f"\n[stream] 检测到缺口，从 {fmt_time(last + step)} 回填补齐...")
                        backfill(symbol, interval, csv_path)
                        last = last_open_time(csv_path)
                    if k["t"] > (last or 0):
                        prior = read_close_vols(csv_path)
                        closes_all = [c for c, _ in prior] + [float(k["c"])]
                        vols_all = [v for _, v in prior] + [float(k["v"])]
                        rsi = rsi_series(closes_all)[-1]
                        obv = obv_series(closes_all, vols_all)[-1]
                        append_kline(csv_path, k, rsi, obv)
                        rsi_str = f" RSI{RSI_PERIOD}={rsi:.2f}" if rsi is not None else ""
                        print(f"\n[stream] 收盘 {fmt_time(k['t'])} "
                              f"O={k['o']} H={k['h']} L={k['l']} C={k['c']} V={k['v']}"
                              f"{rsi_str} OBV={obv:.2f}")
                else:                            # 进行中的 K 线，单行刷新显示
                    print(f"\r[stream] 进行中 {fmt_time(k['t'])} 最新价={k['c']}   ",
                          end="", flush=True)
        except KeyboardInterrupt:
            print("\n[stream] 已停止")
            return
        except Exception as e:
            print(f"\n[stream] 连接异常({e})，{backoff}s 后重连...")
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)
        finally:
            try:
                ws.close()
            except UnboundLocalError:
                pass


# ---------------------------------------------------------------- 入口
def parse_date(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def main():
    p = argparse.ArgumentParser(description="Binance 现货 K 线自动获取（回填+实时，存 CSV）")
    p.add_argument("command", nargs="?", default="both",
                   choices=["backfill", "stream", "both"], help="运行模式，默认 both")
    p.add_argument("-s", "--symbol", default="BTCUSDT", help="交易对，默认 BTCUSDT")
    p.add_argument("-i", "--interval", default="1h", choices=INTERVAL_MS.keys(),
                   help="K线周期，默认 1h")
    p.add_argument("--csv", default=None, help="CSV 路径，默认 data/<symbol>_<interval>.csv")
    p.add_argument("--start", default=None, help="回填起始日期 YYYY-MM-DD（UTC）")
    args = p.parse_args()

    symbol = args.symbol.upper()
    csv_path = args.csv or os.path.join("data", f"{symbol}_{args.interval}.csv")
    start_ms = parse_date(args.start) if args.start else None

    ensure_indicator_columns(csv_path)   # 旧格式文件先补 rsi14/obv 列
    if args.command in ("backfill", "both"):
        backfill(symbol, args.interval, csv_path, start_ms)
    if args.command in ("stream", "both"):
        stream(symbol, args.interval, csv_path)


if __name__ == "__main__":
    main()
