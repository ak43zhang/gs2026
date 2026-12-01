"""测试各数据源返回的精确数量"""
import sys, os
sys.path.insert(0, r'F:\pyworkspace2026\gs2026\src')
os.environ['BOND_TICK_CACHE_ENABLED'] = 'false'

# 直接测试 adata
print("=== adata ===")
try:
    import akshare as ak
    import adata
    import pandas as pd
    
    # adata 原版调用
    try:
        df_ad = adata.stock.market.list_market_current(
            ["120001", "120002", "120003", "110001", "110002", "113000", "113001", "123001", "123002", "123003"]
        )
        print(f"  adata sample result: {df_ad.shape}")
        print(f"  columns: {list(df_ad.columns)}")
    except Exception as e:
        print(f"  adata error: {e}")
    
    # akshare
    try:
        df_ak = ak.bond_zh_hs_cov_spot()
        print(f"\n=== akshare ===")
        print(f"  shape: {df_ak.shape}")
        print(f"  columns: {list(df_ak.columns)}")
        # 统计价格>0的
        if 'trade' in df_ak.columns:
            valid = df_ak[df_ak['trade'] > 0]
            print(f"  price>0: {len(valid)}")
        if 'code' in df_ak.columns:
            print(f"  sample codes: {df_ak['code'].head(5).tolist()}")
    except Exception as e:
        print(f"  akshare error: {e}")

except ImportError as e:
    print(f"Import error: {e}")

# 测试 TDX
print("\n=== TDX ===")
try:
    from gs2026.monitor.monitor_bond import _get_tdx_api, _get_bond_tdx_once
    api = _get_tdx_api()
    if api:
        df_tdx = _get_bond_tdx_once(filter_valid=True)
        print(f"  TDX valid: {df_tdx.shape[0]} bonds")
    else:
        print("  No TDX API")
except Exception as e:
    print(f"  TDX error: {e}")
