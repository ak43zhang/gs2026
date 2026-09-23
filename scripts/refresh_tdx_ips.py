# -*- coding: utf-8 -*-
"""
TDX 行情服务器测速与刷新脚本（第一步：纯测速，零侵入）

功能：
1. 测速 pytdx 内置的全部行情服务器（标准市场 hq_hosts，几十个）
2. 对每个服务器：TCP连通 → pytdx连接 → 实测拉取债券/股票数据 → 记录延迟
3. 筛选出「能真正拉到数据」且延迟最低的服务器
4. 输出可用IP列表到 config/tdx_ips.json（供后续第二步接入）

用法：
    python scripts/refresh_tdx_ips.py

输出：
    config/tdx_ips.json           可用IP列表（按延迟升序）
    刷新结果摘要打印到控制台
"""
import os
import json
import time
import socket
from datetime import datetime

# 结果目录
CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'configs')
os.makedirs(CONFIG_DIR, exist_ok=True)
OUT_JSON = os.path.join(CONFIG_DIR, 'tdx_ips.json')

# 测试用标的（浦发银行，全市场都有）
TEST_SYMBOL = '600000'
TEST_MARKET = 1   # 1=上海
TEST_CATEGORY = 8 # 8=1分钟K线
MIN_BARS = 1      # 至少拉到1条才算可用

# ======================== 可转债报价探针代码 ========================
# 重要：pytdx 的 get_security_quotes 是"全有或全无"——批次中只要有一只代码无效/退市，
# 整批返回空列表。因此探针代码必须全部是当前确实在交易的活跃转债。
# 以下代码经逐只验证有效（深市123xxx + 沪市11xxxx 各只覆盖）
BOND_PROBES = [
    (0, '123072'),  # 深市 乐歌转债 — 有效
    (0, '123076'),  # 深市 强力转债 — 有效
    (1, '111000'),  # 沪市 山鹰转债 — 有效
]
MIN_BOND_QUOTES = 1  # 转债报价至少返回1条就算可用（不要求price>0，非交易时段price正常为0）

# 连接与拉数据的超时（秒）
CONNECT_TIMEOUT = 4
TCP_TIMEOUT = 3


def get_candidate_servers():
    """获取候选服务器列表：pytdx内置 + 代码中已提取的IP"""
    servers = []
    seen = set()

    # 1. pytdx 内置服务器
    try:
        from pytdx.config.hosts import hq_hosts
        for name, ip, port in hq_hosts:
            key = (ip, port)
            if key not in seen:
                seen.add(key)
                servers.append({'name': name, 'ip': ip, 'port': int(port)})
    except Exception as e:
        print(f"[警告] 读取pytdx内置服务器失败: {e}")

    # 2. 代码中已提取的IP（_pool_ips.txt，如果存在）
    pool_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '_pool_ips.txt')
    if os.path.exists(pool_file):
        with open(pool_file, 'r', encoding='ascii', errors='ignore') as f:
            for line in f:
                ip = line.strip()
                if ip and ip.count('.') == 3:
                    for port in (7709, 7721):
                        key = (ip, port)
                        if key not in seen:
                            seen.add(key)
                            servers.append({'name': f'pool_{ip}', 'ip': ip, 'port': port})

    return servers


def tcp_check(ip, port, timeout=TCP_TIMEOUT):
    """TCP连通性检查"""
    try:
        s = socket.create_connection((ip, port), timeout=timeout)
        s.close()
        return True
    except Exception:
        return False


def test_server(api_cls, srv):
    """
    测试单个服务器：连接 + 实测拉数据 + 计时
    可用判定 = 股票K线可拉 且 可转债报价可拉（与实际采集接口一致）
    返回 dict(ip, port, name, tcp, data_bars, bond_quotes, latency_ms, ok)
    """
    ip, port = srv['ip'], srv['port']
    result = {'ip': ip, 'port': port, 'name': srv['name'],
              'tcp': False, 'data_bars': 0, 'bond_quotes': 0,
              'latency_ms': None, 'ok': False}

    # TCP先探
    if not tcp_check(ip, port):
        return result
    result['tcp'] = True

    # pytdx连接 + 拉数据 + 计时
    api = api_cls()
    try:
        t0 = time.time()
        if api.connect(ip, port, time_out=CONNECT_TIMEOUT):
            # 1) 股票K线（基础连通性）
            data = api.get_security_bars(TEST_CATEGORY, TEST_MARKET, TEST_SYMBOL, 0, 5)
            bars = len(data) if data else 0
            result['data_bars'] = bars

            # 2) 可转债报价（与实际采集接口 get_security_quotes 一致）
            # 判定标准：接口能返回报价数据即可，不要求 price>0
            # 原因：非交易时段（开盘前/午间休市/收盘后）price 正常为 0，
            #       不代表 IP 不可用。只要接口有返回，说明服务器连通正常。
            bond_ok = 0
            quotes = api.get_security_quotes(BOND_PROBES)
            if quotes:
                bond_ok = len(quotes)  # 统计返回条数，不检查 price
            result['bond_quotes'] = bond_ok

            latency = round((time.time() - t0) * 1000)
            result['latency_ms'] = latency
            # 双重达标：K线 且 转债报价
            result['ok'] = (bars >= MIN_BARS) and (bond_ok >= MIN_BOND_QUOTES)
            api.disconnect()
    except Exception:
        try:
            api.disconnect()
        except Exception:
            pass

    return result


def main():
    print("=" * 60)
    print("TDX 服务器测速开始")
    print("=" * 60)

    try:
        from pytdx.hq import TdxHq_API
    except Exception as e:
        print(f"[错误] pytdx 未安装或导入失败: {e}")
        return

    servers = get_candidate_servers()
    print(f"候选服务器: {len(servers)} 个")
    print(f"判定标准: get_security_quotes 可转债报价返回数 ≥ {MIN_BOND_QUOTES} 条（不要求price>0，非交易时段price正常为0）")
    print(f"探针代码（{len(BOND_PROBES)}只，全有效）: {[c for m,c in BOND_PROBES]}")
    print("-" * 60)

    results = []
    for idx, srv in enumerate(servers, 1):
        r = test_server(TdxHq_API, srv)
        results.append(r)
        status = "OK " if r['ok'] else ("TCP" if r['tcp'] else "×  ")
        lat = f"{r['latency_ms']}ms" if r['latency_ms'] is not None else "-"
        print(f"  [{idx:>2}/{len(servers)}] {status} {r['ip']}:{r['port']} "
              f"bars={r['data_bars']} bond_quotes={r['bond_quotes']} {lat}")

    # 筛选可用（能拉到数据），按延迟升序
    usable = [r for r in results if r['ok']]
    usable.sort(key=lambda x: x['latency_ms'])

    print("-" * 60)
    print(f"总候选: {len(servers)} | TCP通: {sum(1 for r in results if r['tcp'])} "
          f"| 能拉数据: {sum(1 for r in results if r['data_bars']>0)} "
          f"| 转债报价可用: {len(usable)}")

    # 取前15个写入配置
    top = usable[:15]
    output = {
        'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'test_symbol': TEST_SYMBOL,
        'total_candidates': len(servers),
        'tcp_ok': sum(1 for r in results if r['tcp']),
        'data_ok': len(usable),
        'servers': [{'ip': r['ip'], 'port': r['port'],
                     'latency_ms': r['latency_ms'], 'name': r['name'],
                     'bond_quotes': r['bond_quotes']} for r in top]
    }
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print("=" * 60)
    print(f"可用服务器 TOP{len(top)} (按延迟):")
    for r in top:
        print(f"  {r['ip']}:{r['port']}  {r['latency_ms']}ms")
    print("=" * 60)
    print(f"结果已写入: {OUT_JSON}")

    # 短结论行（ASCII，保证可读）
    lat_min = top[0]['latency_ms'] if top else -1
    print(f"VERDICT candidates={len(servers)} tcp_ok={output['tcp_ok']} "
          f"data_ok={len(usable)} best_latency={lat_min}")

    # 额外写一个纯ASCII短摘要文件，便于读取
    summary_dir = r'C:\Users\win10_zq\.stepclaw\workspace-main-3'
    try:
        with open(os.path.join(summary_dir, 'tdx_refresh_verdict.txt'), 'w', encoding='ascii') as f:
            f.write(f"candidates={len(servers)} tcp_ok={output['tcp_ok']} "
                    f"data_ok={len(usable)} best_latency={lat_min}")
    except Exception:
        pass


if __name__ == '__main__':
    main()
