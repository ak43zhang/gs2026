---
name: ai-prompt-refactor
description: AI 分析服务的 Prompt 工程化与 LLM 提供商抽象。统一多提供商（DeepSeek/阶跃/智谱/百度/火山）的分析接口，将散落的 prompt 模板化为可维护、可版本化的结构。触发场景：用户说"AI 分析""prompt 优化""LLM 抽象""多模型统一""prompt 模板""AI 服务重构"。
---

# AI Prompt Refactor

多 LLM 提供商的统一抽象 + Prompt 模板化 + 调用去重。

## 问题模式

典型痛点（来自 GS2026 项目）：
- 5 个 AI 提供商各自实现了几乎相同的 4 类分析，代码重复率 >70%
- Prompt 散落在 10+ 文件中，每处微调都要改多处
- 无调用去重：同一内容可能被多个分析任务重复调用 LLM
- 无缓存策略：相同输入反复请求 API，浪费 token 和时间

## 工作流程

### 第一步：分析现有 AI 调用

扫描项目中所有 LLM 调用点：
```bash
# 找到所有调用 LLM API 的文件
grep -rl "chat_completion\|generate\|api_key" src/
```

统计：
- 提供商数量及各自动用次数
- 共享的分析类型（公告分析、新闻分析、事件分析、涨停分析...）
- Prompt 重复度（相同或高度相似的 prompt 出现次数）

### 第二步：LLM 提供商抽象

定义统一接口，所有提供商实现同一协议：

```python
class LLMProvider(ABC):
    @abstractmethod
    def chat(self, messages: list[dict], **kwargs) -> str:
        """发送对话请求，返回文本"""
        pass

    @abstractmethod
    def estimate_tokens(self, messages: list[dict]) -> int:
        """估算 token 消耗"""
        pass
```

各提供商只需实现 `chat()` 和 `estimate_tokens()`，调用方不感知底层差异。

### 第三步：Prompt 模板化

将散落的 prompt 提取为结构化模板：

```python
# ❌ 散落
prompt = f"你现在是...请分析：{content}"

# ✅ 模板化
from gs2026.analysis.prompts import AnalysisPrompt

prompt = AnalysisPrompt.ANNOUNCEMENT.render(
    content=content,
    importance=importance_score,
    style="concise"
)
```

模板原则：
- 常量区（角色定义、评分标准）与变量区（输入内容、风格指令）分离
- 每个分析类型一个模板，命名清晰
- 模板版本化（如 `cls: '1.0.0'`），便于迭代和 A/B 测试

### 第四步：调用去重 + 缓存

**内容哈希去重**：对 (分析类型, 输入内容) 计算哈希，相同输入不重复调用。

```python
import hashlib

def _content_hash(analysis_type: str, content: str) -> str:
    key = f"{analysis_type}:{content}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]
```

**分级 TTL 缓存**：
- 公告/事件分析：48h TTL（内容不会变）
- 新闻/市场分析：2h TTL（时效性强）
- 实时异动分析：不缓存（必须最新）

### 第五步：成本监控

每次 LLM 调用记录：
- 输入/输出 token 数
- 实际费用
- 响应时间
- 提供商 + 模型

定期生成成本报告，识别高消耗场景。

## 关键经验

### Prompt 结构化模板（GS2026 参考）
```
第一部分：角色定义（固定）
第二部分：评分标准（固定，JSON 结构）
第三部分：输入内容（变量）
第四部分：输出格式要求（固定）
```

### 多提供商配置
```yaml
# settings.yaml
llm:
  providers:
    deepseek:
      model: "deepseek-chat"
      timeout: 30
    stepfun:
      model: "step-2-16k"
      timeout: 30
  routing:
    default: "deepseek"
    fallback: ["stepfun"]
```

### 避免的问题
- ❌ 硬编码 API key 在代码中 → 用环境变量
- ❌ 无超时 → API 卡住阻塞整个分析流水线
- ❌ 无重试 → 网络抖动导致任务失败
- ❌ 无 fallback → 单一提供商宕机 = 整个 AI 功能不可用

## 参考实现

- Prompt 模板：`analysis/worker/message/prompts.py`
- 各提供商实现：`analysis/worker/message/deepseek/`、`zhipuqingyan/`、`baidu/`、`huoshanfangzhou/`
- 分析服务：`dashboard2/services/notice_analysis_service.py`、`domain_analysis_service.py`、`ztb_analysis_service.py`
