---
name: python-code-health
description: Python 项目代码质量审计与规范治理。扫描魔法数字、类型注解覆盖率、错误处理一致性、安全基线（密钥管理）、函数复杂度。触发场景：用户说"代码质量""扫描魔法数字""类型注解""代码规范""安全基线""审计"。
---

# Python Code Health

代码质量审计 → 问题分级 → 渐进式治理。

## 工作流程

### 第一步：项目画像

```
文件总数、总代码行数、最大 N 个文件（识别巨型文件）
依赖清单（requirements.txt / pyproject.toml）
测试覆盖率（如有 .coverage）
```

### 第二步：质量维度扫描

逐维度扫描，输出问题清单。

#### 维度 1：魔法数字

**扫描方法**：对关键目录中的 `.py` 文件，提取所有字面量数字（排除年份、ID、大数）。

**识别规则**：
- 数字出现在条件判断、函数参数、字典 key 中
- 无注释说明含义
- 相同数字在多处重复出现
- 大于 10000 的整数自动排除（可能是 ID/时间戳）

**处理**：统一迁移到 `constants.py`，按业务分类组织在类中。

**示例**：
```python
# ❌ 散落
if amount_rank <= 500 and zf_30 >= 0.2 and momentum >= 50:

# ✅ 集中
from gs2026.monitor.constants import Top30Filter
if amount_rank <= Top30Filter.STOCK_AMOUNT_RANK_MAX:
```

#### 维度 2：类型注解覆盖率

**扫描方法**：用 `ast` 解析每个函数的参数和返回值是否有注解。

**目标**：核心模块 ≥ 80%，工具模块 ≥ 50%。

**优先级**：公共 API → 数据模型 → 工具函数。

#### 维度 3：错误处理一致性

检查 try/except 的风格是否统一：
- 是 `logger.error(e)` + `raise` / `return None` / `pass`？
- 是否有裸 `except:`（应改为 `except Exception:`）
- 是否有 `sys.exit()` 或 `os._exit()`（库代码中禁止）

#### 维度 4：安全基线

- [ ] `settings.yaml` / `config.yaml` 中是否有明文密钥、密码、API key
- [ ] `.gitignore` 是否包含 `.env`、`*.key`、`secrets/`
- [ ] Git 历史中是否已提交过密钥（如有需轮换）
- [ ] 是否有 `print` 语句可能输出敏感数据

#### 维度 5：巨型文件识别

单文件 > 500 行即提示拆分；> 1000 行强制建议拆分。

拆分策略：按职责提取子模块，保持公开 API 不变。

### 第三步：出具治理方案

按维度输出：
- **✅ 已达标**：无需处理
- **🔄 建议改进**：有收益但非紧急
- **🔴 必须修复**：有安全风险或影响可维护性

## 关键经验

### 常量组织模板
```python
class CategoryName:
    """中文说明该类管理什么业务域的常量"""
    KEY = value   # 注释：含义 + 业务背景
```

按业务域分大类（Tick/Redis/Filter/Storage/...），每个类一个职责。

### 类型注解优先级
1. 公共函数（被多处调用）→ 最先补
2. 类属性和 `__init__` → 其次
3. 私有辅助函数 → 最后

### 安全迁移步骤
1. 新建 `configs/.env`，写入所有密钥
2. `settings.yaml` 改为 `${ENV_VAR}` 引用
3. `configs/.env` 加入 `.gitignore`
4. 轮换所有已在 Git 历史中的密钥
5. 用 `git log -p | grep -i "api_key\|password\|secret"` 检查历史泄露

## 输出格式

出具《代码质量审计报告》：
1. 项目画像（文件/行数/依赖）
2. 各维度问题清单（位置 + 严重度 + 修复建议）
3. 治理路线图（本周/本月/长期）
