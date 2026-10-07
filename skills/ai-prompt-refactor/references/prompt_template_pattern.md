# Prompt 模板化设计模式

将散落的 prompt 文本改造为结构化、可维护、可版本化的模板系统。

## 问题

prompts.py 往往演变成巨型文件（GS2026 中 57.7KB），问题：
- 相同内容在多处重复（如"顶级游资量化分析师"角色定义出现 10+ 次）
- 修改一处需要同步改多处，容易遗漏
- 无版本控制，迭代中无法追溯"哪个版本对应哪个效果"
- 难以 A/B 测试不同 prompt 版本

## 模板结构

```
prompts.py
├── 第一部分：常量区（固定文本）
│   ├── ROLE_PROMPT（角色定义）
│   ├── IMPORTANCE_SCORING（评分标准）
│   └── OUTPUT_FORMAT（输出格式）
├── 第二部分：数据结构模板（固定 JSON Schema）
└── 第三部分：构造函数（组装完整 prompt）
```

## 实现模式

### 模式 A：类常量 + render 方法

```python
class AnalysisPrompt:
    """公告分析 Prompt 模板"""

    # 常量区（不随调用变化）
    ROLE = "你现在是顶级一级游资专属量化风控分析师..."
    SCORING_RULES = """
重要程度评分：
    5分 = 国家级政策/全球核心产能/关键原材料突发断供...
    4分 = 部委/地方政策/行业重大事件...
    ...
    """

    # 模板骨架
    TEMPLATE = """{ROLE}

{SCORING_RULES}

## 待分析内容
{CONTENT}

## 分析要求
{REQUIREMENTS}
"""

    @classmethod
    def render(cls, content: str, style: str = "concise") -> str:
        """组装完整 prompt"""
        requirements = {
            "concise": "请用 200 字以内给出核心判断",
            "detailed": "请给出完整分析，包含逻辑链条",
        }.get(style, "")

        return cls.TEMPLATE.format(
            ROLE=cls.ROLE,
            SCORING_RULES=cls.SCORING_RULES,
            CONTENT=content,
            REQUIREMENTS=requirements,
        )
```

### 模式 B：版本化模板

```python
class AnnouncementPrompt:
    VERSION = "1.0.0"

    # v1.0.0 模板
    @classmethod
    def render_v1(cls, content, ...):
        ...

    # v1.1.0 模板（可并行存在，支持 A/B 测试）
    @classmethod
    def render_v1_1(cls, content, ...):
        ...
```

### 模式 C：JSON Schema 模板（用于结构化输出）

```python
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "importance": {"type": "integer", "minimum": 1, "maximum": 5},
        "category": {"type": "string"},
        "logic": {"type": "string"},
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "impact": {"type": "string", "enum": ["利好", "利空", "中性"]}
                }
            }
        }
    },
    "required": ["importance", "category", "logic"]
}
```

## 治理检查清单

- [ ] 每个分析类型只有一个模板类
- [ ] 角色定义/评分标准等常量只出现一次
- [ ] 模板版本号与 corpus_version 对齐
- [ ] 支持 `style` 参数切换详略（而非复制粘贴变体）
- [ ] 所有模板通过一个入口访问（`prompts.py` 的 `__init__.py` 导出）

## 迁移步骤

1. 识别重复的 prompt 片段 → 提取为类常量
2. 识别相似但有差异的 prompt → 用参数化模板合并
3. 为每个模板类添加版本号
4. 添加 render() 方法统一入口
5. 用 `scan_prompts.py` 脚本检查重复率
