#!/usr/bin/env python3
"""BNB Chain（BSC）链上实时数据速览

数据源（全部免费、无需 key，均为本机网络实测可达）：
  - 稳定币净流入:  48.club BSC 节点 getLogs 直数 USDT/USDC/FDUSD 近 N 小时
                  mint/burn 事件（新铸币 - 销毁 = 净流入/流出）
  - 市场快照:      Gate.io 现货 BNB/USDT 实时价
  - 链级全景:      DefiLlama（本机直连时通时断，失败仅告警不中断）

说明：
  - 本机网络下 DefiLlama/GeckoTerminal 等链上聚合平台均不可达（DNS/超时），
    DEX 全链交易量没有稳定的免费实时源；DefiLlama 小节保留，网络放行时可用。
  - 48.club 节点支持历史 getLogs（大响应约 1.5MB 截断，已做自适应二分）、
    eth_call 仅支持 latest（历史区块 'not supported'），故净流入用事件直数。

用法: python bsc_chain_stats.py [--hours 24]
"""

import argparse
import gc
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse

CN = timezone(timedelta(hours=8))

RPC48 = "https://rpc-bsc.48.club"          # 支持历史 getLogs（flap_new_scan.py 同款）
RPC_SUPPLY = [                              # eth_call latest 用（第一个成功即可）
    RPC48,
    "https://bsc-rpc.publicnode.com",
]

# 币安桥接版稳定币（BSC 上发行量前三，18 位小数）
STABLES = [
    ("USDT", "0x55d398326f99059fF775485246999027B3197955"),
    ("USDC", "0x8AC76a51cc950d9822D68b83fE1Ad97B32Cd580d"),
    ("FDUSD", "0xc5f0f7b66764F6ec8C8Dff7BA683102295E16409"),
]
# keccak256("Transfer(address,address,uint256)")，ERC20 标准事件
T_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ZERO32 = "0x" + "00" * 32
TOTAL_SUPPLY = "0x18160ddd"
CHUNK = 5000                              # 48.club 单次 getLogs 区块范围上限
WORKERS = 4                                # 大 JSON 响应 churn 下保守并发，防内存峰值

UA = ("-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "Chrome/126.0 Safari/537.36")


DOH = "https://dns.alidns.com/resolve?name={}&type=A"
_ip_cache = {}


def resolve_ip(host):
    """系统 DNS 对部分域名间歇性失败，改走阿里 DoH 解析并固定 IP。"""
    if host in _ip_cache:
        return _ip_cache[host]
    proc = subprocess.run(
        ["curl", "-sL", "--max-time", "8", *UA, DOH.format(host)],
        capture_output=True, text=True, encoding="utf-8")
    d = json.loads(proc.stdout)
    for a in d.get("Answer", []):
        if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", a.get("data", "")):
            _ip_cache[host] = a["data"]
            return a["data"]
    raise RuntimeError(f"DoH 解析 {host} 失败: {proc.stdout[:150]}")


def rpc_at(node, method, params, max_time=45):
    req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    host = urlparse(node).hostname
    ip = resolve_ip(host)
    for attempt in range(2):
        proc = subprocess.run(
            ["curl", "-sL", "--max-time", str(max_time), *UA,
             "--resolve", f"{host}:443:{ip}",
             "-X", "POST", node, "-H", "Content-Type: application/json", "-d", req],
            capture_output=True, text=True, encoding="utf-8")
        if proc.stdout.strip():
            res = json.loads(proc.stdout)
            if "result" not in res:
                raise RuntimeError(f"{res.get('error', {}).get('message', res.get('error'))}")
            return res["result"]
        if attempt == 1:
            raise RuntimeError(f"空响应 rc={proc.returncode}")
        _ip_cache.pop(host, None)   # 换 IP 重试一次
        ip = resolve_ip(host)


def section(fn):
    """每节独立容错：失败只告警，不中断整体。"""
    def wrap(*a, **kw):
        try:
            fn(*a, **kw)
        except Exception as e:
            print(f"[warn] {fn.__name__} 失败: {str(e)[:200]}")
    return wrap


def usd(v):
    return f"${v:,.2f}" if isinstance(v, (int, float)) else str(v)


def pct(v):
    return f"{v:+.2f}%" if isinstance(v, (int, float)) else str(v)


def block_window(hours):
    """校准出块时间，返回 (当前区块, N 小时前区块估计, 每块秒数)。"""
    cur_blk = int(rpc_at(RPC48, "eth_blockNumber", []), 16)
    ts_now = int(rpc_at(RPC48, "eth_getBlockByNumber", [hex(cur_blk), False])["timestamp"], 16)
    probe = max(cur_blk - 2000, 0)
    ts_old = int(rpc_at(RPC48, "eth_getBlockByNumber", [hex(probe), False])["timestamp"], 16)
    per_block = (ts_now - ts_old) / (cur_blk - probe)
    return cur_blk, cur_blk - int(hours * 3600 / per_block), per_block


def logs_sum(token, topics, blk_lo, blk_hi, value_fn, chunk=CHUNK):
    """按块分片并发 getLogs 流式求和：解析完立即累加释放，不攒日志列表。
    单响应被节点截断时自适应二分重试（48.club 大响应约 1.5MB 截断）。"""
    chunks = [(lo, min(lo + chunk - 1, blk_hi)) for lo in range(blk_lo, blk_hi + 1, chunk)]

    def sum_range(lo, hi, depth=0):
        if lo > hi:
            return 0.0
        try:
            logs = rpc_at(RPC48, "eth_getLogs", [{
                "address": token, "topics": topics,
                "fromBlock": hex(lo), "toBlock": hex(hi)}])
            return sum(value_fn(lg) for lg in logs)
        except json.JSONDecodeError:
            if depth >= 6:
                raise
            mid = (lo + hi) // 2
            return sum_range(lo, mid, depth + 1) + sum_range(mid + 1, hi, depth + 1)

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(sum_range, lo, hi) for lo, hi in chunks]
        tot = 0.0
        for i, f in enumerate(as_completed(futs)):
            tot += f.result()
            if i % 20 == 19:
                gc.collect()   # 长时间 churn 大响应，定期把内存还给系统
        return tot


def supply_latest(token):
    last = None
    for n in RPC_SUPPLY:
        try:
            return int(rpc_at(n, "eth_call",
                              [{"to": token, "data": TOTAL_SUPPLY}, "latest"]), 16) / 1e18
        except Exception as e:
            last = e
    raise RuntimeError(f"{token} 当前供应查询失败（最后错误: {last}）")


def probe_filters(token, blk_lo, blk_hi):
    """采样 3 段验证节点是否 honor 位置过滤（48.club 对带 null 的 OR 过滤
    实测不可靠）。返回 True=可用快速路径 / False=不可用 / None=无法判定。"""
    span = blk_hi - blk_lo
    for i in (1, 2, 3):
        lo = blk_lo + span * i // 4
        hi = min(lo + 500, blk_hi)
        base = {"address": token, "fromBlock": hex(lo), "toBlock": hex(hi)}
        try:
            all_l = rpc_at(RPC48, "eth_getLogs", [{**base, "topics": [[T_TRANSFER]]}])
            mint_l = rpc_at(RPC48, "eth_getLogs", [{**base, "topics": [[T_TRANSFER, ZERO32]]}])
            burn_l = rpc_at(RPC48, "eth_getLogs",
                            [{**base, "topics": [[T_TRANSFER, None, ZERO32]]}])
        except Exception:
            return None
        if not (mint_l or burn_l):
            continue   # 该采样段恰好无 mint/burn，换一段再试
        ok_mint = len(mint_l) < len(all_l) and all(
            t["topics"][1] == ZERO32 for t in mint_l)
        ok_burn = len(burn_l) < len(all_l) and all(
            t["topics"][2] == ZERO32 for t in burn_l)
        return ok_mint and ok_burn
    return None


def scan_net(token, blk_lo, blk_hi):
    """窗口内净铸币 = mint - burn。位置过滤可用时走快速路径（每段两次
    小请求），否则拉全部 Transfer 客户端分类（慢但正确）。"""
    fast = probe_filters(token, blk_lo, blk_hi)
    chunks = [(lo, min(lo + CHUNK - 1, blk_hi)) for lo in range(blk_lo, blk_hi + 1, CHUNK)]

    if fast:
        def one(lo, hi):
            def get(topics, sign):
                logs = rpc_at(RPC48, "eth_getLogs", [{
                    "address": token, "topics": topics,
                    "fromBlock": hex(lo), "toBlock": hex(hi)}])
                return sign * sum(int(lg["data"], 16) for lg in logs) / 1e18
            return (get([[T_TRANSFER, ZERO32]], 1)
                    + get([[T_TRANSFER, None, ZERO32]], -1))
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = [ex.submit(one, lo, hi) for lo, hi in chunks]
            tot = 0.0
            for i, f in enumerate(as_completed(futs)):
                tot += f.result()
                if i % 20 == 19:
                    gc.collect()
            return tot

    def value(lg):
        amt = int(lg["data"], 16) / 1e18
        if lg["topics"][1] == ZERO32:
            return amt
        if lg["topics"][2] == ZERO32:
            return -amt
        return 0.0
    return logs_sum(token, [[T_TRANSFER]], blk_lo, blk_hi, value, chunk=2000)


# ---------- 各数据小节 ----------

@section
def stable_section(hours):
    """稳定币净流入：mint(+)/burn(-) 事件求和（scan_net 内部自适应
    快速/全量两条路径，对节点过滤器缺陷免疫）。"""
    cur_blk, blk_24h, per_block = block_window(hours)
    print(f"【2】稳定币链上净流入（48.club 直数 mint/burn，近 {hours:g} 小时）")
    print(f"  区块 {cur_blk}，出块 {per_block:.2f}s/块，{hours:g}h 前区块 ≈ {blk_24h}")
    print(f"    {'稳定币':<8}{'当前供应':>16}{'窗口净铸币':>16}")
    tot_net = 0.0
    for name, addr in STABLES:
        code = rpc_at(RPC48, "eth_getCode", [addr, "latest"])
        if code == "0x":
            print(f"    [warn] {name} {addr} 链上无合约代码，跳过")
            continue
        print(f"    扫描 {name} mint/burn …", end="", flush=True)
        now = supply_latest(addr)
        net = scan_net(addr, blk_24h, cur_blk)
        print(f"\r    {name:<8}{usd(now):>16}{usd(net):>16}", flush=True)
        tot_net += net
    print(f"  合计 {hours:g}h 净流入: {usd(tot_net)}（{'净流入' if tot_net >= 0 else '净流出'}，"
          f"即链上新铸币 - 销毁）")


@section
def market_section():
    """BNB 实时价（Gate.io，本机网络可达）。"""
    url = "https://api.gateio.ws/api/v4/spot/tickers?currency_pair=BNB_USDT"
    proc = subprocess.run(
        ["curl", "-sL", "--max-time", "10", *UA, url],
        capture_output=True, text=True, encoding="utf-8")
    t = json.loads(proc.stdout)[0]
    print("【1】市场快照（Gate.io 现货）")
    print(f"  BNB: {float(t['last']):,.2f} USDT  | 24h {float(t['change_percentage']):+.2f}%"
          f"  | 24h 高 {float(t['high_24h']):,.2f} / 低 {float(t['low_24h']):,.2f}")


@section
def defillama_section():
    """链级全景（DefiLlama），本机网络下大概率告警，仅作参考。"""
    def curl_get(url, max_time):
        return subprocess.run(
            ["curl", "-sL", "--max-time", str(max_time), *UA, url],
            capture_output=True, text=True, encoding="utf-8")

    def try_url(url, max_time):
        proc = curl_get(url, max_time)
        if not proc.stdout.strip():
            raise RuntimeError(f"空响应 rc={proc.returncode}")
        return json.loads(proc.stdout)

    d = None
    for u, tmo in [("https://api.llama.fi/v2/chains", 10),
                   ("https://r.jina.ai/https://api.llama.fi/v2/chains", 30)]:
        try:
            d = try_url(u, tmo)
            break
        except Exception:
            continue
    if d is None:
        raise RuntimeError("DefiLlama 不可达（本机网络限制）")
    for c in d:
        if c.get("name") == "BSC" or c.get("gecko_id") == "binancecoin":
            print("【3】链级全景（DefiLlama）")
            print(f"  全链 TVL: {usd(c.get('tvl'))}   | 24h {pct(c.get('change_1d'))}"
                  f"  | 7d {pct(c.get('change_7d'))}  | 1m {pct(c.get('change_1m'))}")
            break
    else:
        raise RuntimeError("/v2/chains 里没找到 BSC 条目")
    # DEX 交易量（链级 overview，大小写都试）
    for u in ("https://api.llama.fi/overview/dexs/bsc?excludeTotalDataChart=true"
              "&excludeTotalDataChartBreakdown=true",
              "https://api.llama.fi/overview/dexs/BSC?excludeTotalDataChart=true"
              "&excludeTotalDataChartBreakdown=true"):
        try:
            d2 = try_url(u, 15)
            if d2.get("total24h") is not None:
                print(f"  24h DEX 交易量: {usd(d2.get('total24h'))}"
                      f"  7d: {usd(d2.get('total7d'))}  30d: {usd(d2.get('total30d'))}"
                      f"  | 24h变化 {pct(d2.get('change_1d'))}")
                return
        except Exception:
            continue
    print("  [warn] DEX 交易量接口不可用")


def main():
    p = argparse.ArgumentParser(description="BNB Chain（BSC）链上数据速览")
    p.add_argument("--hours", type=float, default=24.0, help="净流入统计窗口（小时）")
    args = p.parse_args()

    t0 = time.time()
    print(f"BNB Chain (BSC) 链上速览 @ {datetime.now(CN):%Y-%m-%d %H:%M:%S} (UTC+8)\n")
    market_section()
    print()
    stable_section(args.hours)
    print()
    defillama_section()
    print(f"\n耗时 {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
