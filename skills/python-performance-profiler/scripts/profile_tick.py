#!/usr/bin/env python3
"""
快速性能探针：用 cProfile 定位 Python 函数的 Top N 最慢调用。

用法：
    python profile_tick.py <script.py> [args...]          # 运行脚本并分析
    python profile_tick.py --function func_name <script>  # 只看指定函数
    python profile_tick.py --sort time|cumulative         # 排序方式（默认 cumulative）

示例：
    python profile_tick.py monitor_stock.py --once
    python profile_tick.py --function _run_all --sort time
"""

import cProfile
import pstats
import io
import sys
import argparse
from pstats import SortKey


def run_profile(script_path: str, script_args: list, sort_key: str, top_n: int, func_filter: str = None):
    """运行脚本并输出性能报告"""
    pr = cProfile.Profile()

    # 运行目标脚本
    pr.enable()
    try:
        # 构建 __main__ 模拟
        import runpy
        sys.argv = [script_path] + script_args
        runpy.run_path(script_path, run_name="__main__")
    except SystemExit:
        pass
    finally:
        pr.disable()

    # 输出报告
    s = io.StringIO()
    sort = SortKey.CUMULATIVE if sort_key == "cumulative" else SortKey.TIME

    ps = pstats.Stats(pr, stream=s)
    if func_filter:
        ps = ps.sort_stats(sort).print_stats(func_filter)
    else:
        ps = ps.sort_stats(sort).print_stats(top_n)

    output = s.getvalue()
    print(output)

    # 额外：输出总耗时
    total_time = sum(t for _, _, _, t, _ in pr.getstats() if t)
    print(f"\n总耗时: {total_time:.2f}s")
    print(f"排序方式: {sort_key}")
    print(f"Top {top_n} 最慢函数")


def main():
    parser = argparse.ArgumentParser(description="Python 函数性能探针")
    parser.add_argument("script", help="要分析的 Python 脚本路径")
    parser.add_argument("args", nargs="*", help="传递给脚本的参数")
    parser.add_argument("--sort", choices=["time", "cumulative"], default="cumulative",
                        help="排序方式：time=自身耗时, cumulative=含子调用总耗时")
    parser.add_argument("--top", type=int, default=20, help="显示 Top N 最慢函数")
    parser.add_argument("--function", help="只显示匹配此函数名的统计")
    args = parser.parse_args()

    run_profile(args.script, args.args, args.sort, args.top, args.function)


if __name__ == "__main__":
    main()
