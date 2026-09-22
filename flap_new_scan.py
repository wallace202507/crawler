#!/usr/bin/env python3
"""Flap 发射台上新检查：读 BSC 链上 Portal 合约的 TokenCreated 事件（近 N 天）

数据源：Flap Portal 合约 0xe2cE6ab80874Fa9Fa2aAE65D277Dd6B8e65C9De0
（BSC，来自 four-flap-meme-sdk 的 FLAP_PORTAL_ADDRESSES），事件 ABI：
  TokenCreated(uint256 ts, address creator, uint256 nonce, address token,
               string name, string symbol, string meta)
  LaunchedToDEX(address token, address pool, uint256 amount, uint256 eth)
RPC: rpc-bsc.48.club（48.club BSC 节点，支持历史 getLogs，单次限 5000 块；
publicnode 免费档只给最近 ~45 分钟）。

断点续传：每扫完一个顶层块段就把原始日志追加进 data/flap_logs_cache.jsonl，
块段起点记入 data/flap_scan_state.txt；重跑自动跳过已完成块段，最后从缓存解码。

用法: python3 flap_new_scan.py [--days 7]
"""

import argparse
import csv
import json
import os
import time
from datetime import datetime, timezone

from Crypto.Hash import keccak

PORTAL = "0xe2cE6ab80874Fa9Fa2aAE65D277Dd6B8e65C9De0"
RPC = "https://rpc-bsc.48.club"   # 48.club BSC 节点
BLOCK_SEC = None       # 运行时用真实块时间戳校准（实测 ~0.45s/块，勿写死）
CHUNK = 5000           # 48.club RPC 单次 getLogs 范围上限
CACHE = os.path.join("data", "flap_logs_cache.jsonl")
STATE = os.path.join("data", "flap_scan_state.txt")


def topic(sig):
    k = keccak.new(digest_bits=256)
    k.update(sig.encode())
    return "0x" + k.hexdigest()


T_CREATED = topic("TokenCreated(uint256,address,uint256,address,string,string,string)")
T_LAUNCH = topic("LaunchedToDEX(address,address,uint256,uint256)")


def rpc(method, params):
    """publicnode 对 urllib 的 TLS 指纹返回 403，改走 curl（Git Bash 自带）。"""
    req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                      "params": params})
    for attempt in range(4):
        try:
            import subprocess
            proc = subprocess.run(
                ["curl", "-sL", "--max-time", "120",
                 "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "Chrome/126.0 Safari/537.36",
                 "-X", "POST", RPC, "-H", "Content-Type: application/json",
                 "-d", req],
                capture_output=True, text=True, encoding="utf-8")
            if proc.stdout.strip():
                return json.loads(proc.stdout)
            raise RuntimeError(f"curl 空响应 rc={proc.returncode}")
        except Exception as e:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def addr_at(b, word_idx):
    return "0x" + b[word_idx * 32 + 12:word_idx * 32 + 32].hex()


def read_str(b, off):
    ln = int.from_bytes(b[off:off + 32], "big")
    return b[off + 32:off + 32 + ln].decode("utf-8", "replace")


def decode_created(data):
    """全部参数非索引 -> data 内按 32 字节字排布。"""
    b = bytes.fromhex(data[2:])
    ts = int.from_bytes(b[0:32], "big")
    return {"ts": ts, "creator": addr_at(b, 1), "token": addr_at(b, 3),
            "name": read_str(b, int.from_bytes(b[4 * 32:5 * 32], "big")),
            "symbol": read_str(b, int.from_bytes(b[5 * 32:6 * 32], "big"))}


def decode_launch(data):
    b = bytes.fromhex(data[2:])
    return addr_at(b, 0)


def fetch_chunk(lo, hi, depth=0):
    """自适应二分：响应超限/截断时对半拆分重试。返回原始 log 列表。"""
    if lo > hi:
        return []
    err = ""
    try:
        res = rpc("eth_getLogs", [{
            "address": PORTAL,
            "topics": [[T_CREATED, T_LAUNCH]],
            "fromBlock": hex(lo), "toBlock": hex(hi)}])
        if "result" in res:
            return res["result"]
        err = str(res.get("error"))
    except Exception as e:
        err = str(e)
    if depth < 8:
        mid = (lo + hi) // 2
        return fetch_chunk(lo, mid, depth + 1) + fetch_chunk(mid + 1, hi, depth + 1)
    print(f"[warn] 区块 {lo}~{hi} 失败: {err[:80]}", flush=True)
    return []


def load_state():
    if os.path.exists(STATE):
        with open(STATE) as f:
            return {int(x) for x in f.read().split()}
    return set()


def main():
    p = argparse.ArgumentParser(description="Flap 发射台上新检查（链上事件，断点续传）")
    p.add_argument("--days", type=float, default=7.0)
    p.add_argument("--workers", type=int, default=4, help="并发块段数")
    p.add_argument("--max-chunks", type=int, default=0,
                   help="单次最多扫 N 段（0=不限；用于分批短跑）")
    p.add_argument("--from-block", type=int, default=None, help="显式起始区块（覆盖默认窗口）")
    p.add_argument("--to-block", type=int, default=None, help="显式结束区块")
    args = p.parse_args()

    cur = args.to_block or int(rpc("eth_blockNumber", [])["result"], 16)
    if args.from_block is not None:
        fr = args.from_block
    else:
        # 动态校准出块时间：查两个已知块的真实时间戳
        def block_ts(b):
            r = rpc("eth_getBlockByNumber", [hex(b), False])
            return int(r["result"]["timestamp"], 16)
        t_cur = block_ts(cur)
        probe = max(cur - 2000, 0)
        dt = t_cur - block_ts(probe)
        per_block = dt / (cur - probe)
        fr = cur - int(args.days * 86400 / per_block) - 100
        print(f"出块时间实测 {per_block:.2f}s/块（{args.days} 天 ≈ "
              f"{(cur - fr) * per_block / 86400:.1f} 天块量）", flush=True)
    print(f"当前区块 {cur}，查询 {args.days} 天（区块 {fr} ~ {cur}）", flush=True)

    done = load_state()
    pending = [lo for lo in range(fr, cur, CHUNK) if lo not in done]
    if args.max_chunks:
        pending = pending[:args.max_chunks]
    n_chunk = (cur - fr) // CHUNK + 1
    print(f"待扫块段 {len(pending)}/{n_chunk}", flush=True)
    with open(CACHE, "a") as cache_f, open(STATE, "a") as state_f:
        if pending:
            from concurrent.futures import ThreadPoolExecutor, as_completed
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                futs = {ex.submit(fetch_chunk, lo, min(lo + CHUNK - 1, cur)): lo
                        for lo in pending}
                for k, fut in enumerate(as_completed(futs), 1):
                    lo = futs[fut]
                    logs = fut.result()
                    for lg in logs:
                        cache_f.write(json.dumps(lg) + "\n")
                    state_f.write(f"{lo}\n")
                    cache_f.flush()
                    state_f.flush()
                    print(f"  完成 {k}/{len(pending)} 段（{lo}），本段 {len(logs)} 条", flush=True)

    # ---------- 解码阶段（缓存全量） ----------
    seen, created, launched = set(), [], set()
    with open(CACHE) as f:
        for line in f:
            lg = json.loads(line)
            key = (lg["blockNumber"], lg["logIndex"])
            if key in seen:
                continue
            seen.add(key)
            if lg["topics"][0].lower() == T_CREATED.lower():
                created.append(decode_created(lg["data"]))
            elif lg["topics"][0].lower() == T_LAUNCH.lower():
                launched.add(decode_launch(lg["data"]))
    print(f"\n缓存日志 {len(seen)} 条（TokenCreated {len(created)}，LaunchedToDEX {len(launched)}）")

    cutoff = time.time() - args.days * 86400
    created.sort(key=lambda e: -e["ts"])
    recent = [e for e in created if e["ts"] >= cutoff]

    out = f"data/flap_new_tokens_{datetime.now(timezone.utc):%Y%m%d}.csv"
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts_utc", "name", "symbol", "token", "creator", "graduated_to_dex"])
        for e in recent:
            w.writerow([datetime.fromtimestamp(e["ts"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                        e["name"], e["symbol"], e["token"], e["creator"],
                        e["token"] in launched])
    print(f"明细 -> {out}（{len(recent)} 个新币）\n")

    by_day = {}
    for e in recent:
        d = datetime.fromtimestamp(e["ts"], tz=timezone.utc).strftime("%m-%d")
        by_day[d] = by_day.get(d, 0) + 1
    print("按日新增:")
    for d in sorted(by_day):
        print(f"  {d}: {by_day[d]} 个")
    print(f"\n近 {args.days} 天共 {len(recent)} 个，其中已毕业到 DEX: "
          f"{sum(1 for e in recent if e['token'] in launched)}")
    print("\n最新 20 个:")
    for e in recent[:20]:
        t = datetime.fromtimestamp(e["ts"], tz=timezone.utc).strftime("%m-%d %H:%M")
        g = "✓DEX" if e["token"] in launched else "曲线中"
        print(f"  {t} UTC  {e['name'][:28]:<28} [{e['symbol'][:14]:<14}] {e['token'][:12]}..  {g}")


if __name__ == "__main__":
    main()
