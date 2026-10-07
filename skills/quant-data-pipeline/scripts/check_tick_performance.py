#!/usr/bin/env python3
"""
检查 tick 流水线性能：从日志文件中提取各阶段耗时，输出统计报告。

用法：
    python check_tick_performance.py <log_file> [--pattern "耗时"]
    python check_tick_performance.py <log_file> --detailed

输出：
    - 平均/最大/最小耗时
    - 超阈值次数（默认 > 3000ms）
    - 各阶段耗时占比
"""

import re
import sys
import os
import json
from pathlib import Path
from collections import defaultdict


def parse_log(filepath: Path, pattern: str):
    """解析日志中的耗时数据"""
    results = []

    # 匹配两种格式：
    # 1. "采集1234ms | 计算567ms | 保存890ms | 总计XXXXms"
    # 2. "耗时: 1234ms"
    total_pattern = re.compile(r'(\w+)[\s:]*(\d+\.?\d*)ms')

    with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            matches = total_pattern.findall(line)
            if matches:
                tick = {}
                for stage, ms in matches:
                    tick[stage] = float(ms)
                if tick:
                    results.append(tick)

    return results


def analyze(ticks: list, threshold_ms: float = 3000):
    """分析耗时数据"""
    if not ticks:
        print("未找到耗时数据")
        return

    # 收集所有阶段名
    all_stages = set()
    for tick in ticks:
        all_stages.update(tick.keys())

    # 排除纯数字key（如"1234"这种误匹配）
    all_stages = {s for s in all_stages if not s.isdigit()}

    print(f"=== Tick 性能报告 ===")
    print(f"总 tick 数: {len(ticks)}")
    print(f"超阈值(>{threshold_ms}ms): {sum(1 for t in ticks if t.get('总计', 0) > threshold_ms)} 次")
    print()

    # 各阶段统计
    for stage in sorted(all_stages):
        values = [t[stage] for t in ticks if stage in t]
        if not values:
            continue
        values.sort()
        n = len(values)
        avg = sum(values) / n
        p95 = values[int(n * 0.95)]
        mx = max(values)
        mn = min(values)
        print(f"  {stage:12s}: avg={avg:7.1f}ms  min={mn:7.1f}ms  max={mx:7.1f}ms  p95={p95:7.1f}ms  (n={n})")

    # 总计
    totals = [t.get('总计', 0) for t in ticks]
    if totals:
        totals.sort()
        n = len(totals)
        avg = sum(totals) / n
        p95 = totals[int(n * 0.95)]
        print(f"\n  {'总计':12s}: avg={avg:7.1f}ms  min={min(totals):7.1f}ms  max={max(totals):7.1f}ms  p95={p95:7.1f}ms  (n={n})")


def main():
    if len(sys.argv) < 2:
        print("用法: python check_tick_performance.py <log_file> [--pattern keyword] [--threshold 3000]")
        sys.exit(1)

    log_file = Path(sys.argv[1])
    if not log_file.exists():
        print(f"文件不存在: {log_file}")
        sys.exit(1)

    threshold = 3000
    pattern = "耗时"

    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--threshold" and i + 1 < len(args):
            threshold = float(args[i + 1])
            i += 2
        elif args[i] == "--pattern" and i + 1 < len(args):
            pattern = args[i + 1]
            i += 2
        else:
            i += 1

    ticks = parse_log(log_file, pattern)
    analyze(ticks, threshold)


if __name__ == "__main__":
    main()
