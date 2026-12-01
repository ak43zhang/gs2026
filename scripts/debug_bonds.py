"""诊断：可转债数量异常"""
import sys, os
sys.path.insert(0, r'F:\pyworkspace2026\gs2026\src')
os.environ['BOND_TICK_CACHE_ENABLED'] = 'false'

from gs2026.monitor.monitor_bond import _get_tdx_api, _get_bond_tdx_once

api = _get_tdx_api()
if not api:
    print("ERROR: No TDX API")
    sys.exit(1)

print("=== filter_valid=False (全量) ===")
df_all = _get_bond_tdx_once(filter_valid=False)
print(f"Shape: {df_all.shape}")
print(f"Columns: {list(df_all.columns)}")

print("\n=== filter_valid=True (默认) ===")
df_valid = _get_bond_tdx_once(filter_valid=True)
print(f"Shape: {df_valid.shape}")

# 分析被过滤掉的
if not df_all.empty and not df_valid.empty:
    all_codes = set(df_all['bond_code'])
    valid_codes = set(df_valid['bond_code'])
    filtered_codes = all_codes - valid_codes
    
    print(f"\n过滤统计:")
    print(f"  总量: {len(all_codes)}")
    print(f"  有效(price>0且volume>0): {len(valid_codes)}")
    print(f"  被过滤(price<=0或volume<=0): {len(filtered_codes)} ({len(filtered_codes)/len(all_codes)*100:.1f}%)")
    
    # 分析被过滤掉的特征
    filtered_df = df_all[df_all['bond_code'].isin(filtered_codes)]
    zero_price = (filtered_df['price'] == 0).sum()
    zero_vol = (filtered_df['volume'] == 0).sum()
    print(f"\n被过滤原因分布:")
    print(f"  price=0: {zero_price}")
    print(f"  volume=0: {zero_vol}")
    print(f"  两者都满足: {((filtered_df['price']==0) & (filtered_df['volume']==0)).sum()}")
    
    print(f"\n被过滤样本 (前5):")
    print(filtered_df[['bond_code','bond_name','price','volume','change_pct']].head(5).to_string())
    
    # 价格分布
    print(f"\n有效数据价格分布:")
    print(df_valid['price'].describe())
    
    # 也检查adata和akshare
    print("\n=== 测试 adata ===")
    try:
        from gs2026.monitor.monitor_bond import get_bond_adata
        df_ad = get_bond_adata()
        print(f"adata shape: {df_ad.shape}")
    except Exception as e:
        print(f"adata error: {e}")
    
    print("\n=== 测试 akshare ===")
    try:
        from gs2026.monitor.monitor_bond import get_bond_akshare
        df_ak = get_bond_akshare()
        print(f"akshare shape: {df_ak.shape}")
    except Exception as e:
        print(f"akshare error: {e}")
