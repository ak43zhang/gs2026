# LLM 提供商抽象接口设计

统一多 LLM 提供商的调用协议，消除代码重复。

## 抽象基类

```python
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

@dataclass
class LLMResponse:
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_estimate: float
    raw_response: dict

class LLMProvider(ABC):
    """LLM 提供商统一接口"""

    @abstractmethod
    def chat(self, messages: list[dict], **kwargs) -> LLMResponse:
        """发送对话请求，返回结构化响应"""
        pass

    @abstractmethod
    def estimate_tokens(self, messages: list[dict]) -> int:
        """估算输入 token 数（用于成本控制和限流）"""
        pass

    @abstractmethod
    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        """估算费用（元）"""
        pass

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """提供商名称"""
        pass
```

## 各提供商实现（仅需实现 4 个方法）

```python
class DeepSeekProvider(LLMProvider):
    def chat(self, messages, **kwargs):
        # 调用 DeepSeek API
        ...
        return LLMResponse(...)

    def estimate_tokens(self, messages): ...
    def estimate_cost(self, i, o): ...
    @property
    def provider_name(self): return "deepseek"

class StepFunProvider(LLMProvider):
    ...
```

## 路由器（fallback 链）

```python
class LLMRouter:
    """多提供商路由器：主提供商失败时自动 fallback"""

    def __init__(self, providers: list[LLMProvider]):
        self.providers = providers

    def chat(self, messages, **kwargs) -> LLMResponse:
        last_error = None
        for provider in self.providers:
            try:
                return provider.chat(messages, **kwargs)
            except Exception as e:
                last_error = e
                continue
        raise last_error
```

## 配置驱动

```yaml
# settings.yaml
llm:
  routing:
    primary: "deepseek"
    fallback: ["stepfun", "zhipu"]
  providers:
    deepseek:
      model: "deepseek-chat"
      timeout: 30
      max_retries: 3
    stepfun:
      model: "step-2-16k"
      timeout: 30
```

## 成本监控装饰器

```python
import time
from functools import wraps

def track_llm_cost(provider_name: str):
    def decorator(func):
        @wraps(func)
        def wrapper(self, messages, **kwargs):
            start = time.time()
            response = func(self, messages, **kwargs)
            latency = (time.time() - start) * 1000
            # 记录成本
            log_cost(
                provider=provider_name,
                model=response.model,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                cost=response.cost_estimate,
                latency_ms=latency,
            )
            return response
        return wrapper
    return decorator
```

## 迁移检查清单

- [ ] 所有 LLM 调用点改为通过 `LLMRouter` 路由
- [ ] 每个提供商实现 `LLMProvider` 抽象基类
- [ ] API key 全部移到环境变量
- [ ] 添加超时（建议 30s）和重试（3 次）
- [ ] 添加成本日志记录
- [ ] 添加 fallback 链（主提供商宕机自动切备用）
