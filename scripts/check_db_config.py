"""通过项目配置获取实际 MySQL 连接信息"""
import sys, os
sys.path.insert(0, r'F:\pyworkspace2026\gs2026\src')

# 不导入 monitor_bond（会触发 redis 连接），直接从配置读取
import yaml

with open(r'F:\pyworkspace2026\gs2026\configs\settings.yaml', 'r', encoding='utf-8') as f:
    config = yaml.safe_load(f)

# 找数据库配置
db = config.get('database', {})
print('=== Database Config ===')
for k, v in db.items():
    if 'password' not in k.lower() and 'secret' not in k.lower():
        print(f'  {k}: {v}')
    else:
        print(f'  {k}: [REDACTED]')

# 也看看 common.url
common = config.get('common', {})
print(f'\ncommon.url: {common.get("url", "NOT FOUND")}')

# 看顶层
print(f'\nTop-level keys: {list(config.keys())}')
