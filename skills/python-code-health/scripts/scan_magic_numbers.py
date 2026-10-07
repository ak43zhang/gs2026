#!/usr/bin/env python3
"""
扫描 Python 项目中散落的魔法数字（magic numbers）。

用法：
    python scan_magic_numbers.py <project_root> [--dirs dir1,dir2] [--skip 10000]

参数：
    project_root  项目根目录
    --dirs        要扫描的子目录（逗号分隔），默认：monitor,dashboard2,utils,collection
    --skip        跳过大于此值的整数（避免年份/时间戳/ID），默认 10000

输出：JSON 格式，每个魔法数字的出现位置（文件、行号、上下文）
"""

import ast
import json
import re
import sys
import os
from pathlib importPath
from collections import defaultdict

# 已知常量（这些不算魔法数字）
KNOWN_CONSTANTS = {
    # 来自 gs2026.monitor.constants
    3, 2.5, 1.5, 13, 64800, 300, 15, 500, 0.2, 50, 60, 10,
    300000, 20000, 0.1, 0.30, 0.20, 2, 0.80, 0.60, 20, 0.05, 4,
    400, 0.03, 0.02, 7709, 3600, 57600, 80, 0.2, 1, 500, 200, 8,
    7, 24, 3600, 5, 600, 800, 8, 8080, 48, 72, 85, 70, 50, 30, 100,
    20, 3, 12, 22, 2, 110, 250, 1000, 2, 1024, 100, 120, 30, 180, 75,
    5, 8, 0.5, 0.2, -999.0, 999.0, 150, 0.03, 0.02, 60, 1_000_000,
}


def scan_file(filepath: Path, skip_threshold: int) -> list:
    """扫描单个文件中的魔法数字"""
    results = []
    try:
        source = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return results

    lines = source.split("\n")
    for lineno, line in enumerate(lines, 1):
        # 跳过注释和字符串
        stripped = line.strip()
        if stripped.startswith("#"):
            continue

        # 匹配数字字面量（排除字符串内的）
        # 匹配：整数、浮点数、负数
        pattern = r'(?<!\w)(\d+\.?\d*|\.\d+)(?!\w)'
        for match in re.finditer(pattern, line):
            raw = match.group(1)
            try:
                value = float(raw) if "." in raw else int(raw)
            except ValueError:
                continue

            # 跳过已知常量和过大的数
            if value in KNOWN_CONSTANTS:
                continue
            if isinstance(value, int) and value > skip_threshold:
                continue
            if isinstance(value, float) and value > skip_threshold:
                continue

            # 跳过字符串中的数字（简单启发式：引号内）
            before = line[:match.start()]
            after = line[match.end():]
            # 如果在同一引号对内，跳过
            if before.count("'") % 2 == 1 or before.count('"') % 2 == 1:
                continue

            results.append({
                "file": str(filepath),
                "line": lineno,
                "value": value,
                "context": line.strip()[:120],
            })

    return results


def scan_project(root: Path, dirs: list, skip: int) -> dict:
    """扫描整个项目"""
    all_results = []
    for subdir in dirs:
        target = root / subdir
        if not target.exists():
            continue
        for pyfile in target.rglob("*.py"):
            # 跳过 __pycache__ 和 .pyc
            if "__pycache__" in pyfile.parts:
                continue
            all_results.extend(scan_file(pyfile, skip))

    # 按值分组
    by_value = defaultdict(list)
    for r in all_results:
        by_value[r["value"]].append(r)

    # 只保留出现 ≥ 2 次的（单次出现可能是特例）
    repeated = {k: v for k, v in by_value.items() if len(v) >= 2}

    return {
        "total_candidates": len(all_results),
        "repeated_values": len(repeated),
        "by_value": {str(k): v for k, v in sorted(repeated.items())},
    }


def main():
    if len(sys.argv) < 2:
        print("用法: python scan_magic_numbers.py <project_root> [--dirs dir1,dir2] [--skip 10000]")
        sys.exit(1)

    root = Path(sys.argv[1])
    dirs = ["monitor", "dashboard2", "utils", "collection"]
    skip = 10000

    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--dirs" and i + 1 < len(args):
            dirs = args[i + 1].split(",")
            i += 2
        elif args[i] == "--skip" and i + 1 < len(args):
            skip = int(args[i + 1])
            i += 2
        else:
            i += 1

    result = scan_project(root, dirs, skip)

    print(f"=== 魔法数字扫描报告 ===")
    print(f"项目: {root}")
    print(f"扫描目录: {dirs}")
    print(f"候选总数: {result['total_candidates']}")
    print(f"重复出现值: {result['repeated_values']}")
    print()

    for value, locations in sorted(result["by_value"].items(), key=lambda x: -len(x[1])):
        print(f"  值 {value} 出现 {len(locations)} 次:")
        for loc in locations[:5]:  # 最多显示 5 个位置
            print(f"    {loc['file']}:{loc['line']}  →  {loc['context']}")
        if len(locations) > 5:
            print(f"    ... 还有 {len(locations) - 5} 处")
        print()


if __name__ == "__main__":
    main()
