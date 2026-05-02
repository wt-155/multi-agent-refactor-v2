"""多模型客户端 - 统一的LLM API调用层."""

from __future__ import annotations

import logging
import time
from typing import Any

import anthropic
import httpx
from openai import AsyncOpenAI

from multi_agent_refactor.config import ModelConfig

logger = logging.getLogger(__name__)


class ModelClient:
    """统一的LLM客户端，支持Anthropic/OpenAI/DeepSeek/智谱等."""

    def __init__(self, config: ModelConfig) -> None:
        self.config = config
        self.provider = config.provider.lower()
        self._stats = {"calls": 0, "tokens_in": 0, "tokens_out": 0, "errors": 0, "total_cost_ms": 0}
        self._init_client()

    def _init_client(self) -> None:
        cfg = self.config
        if self.provider == "anthropic":
            self._client = anthropic.AsyncAnthropic(api_key=cfg.api_key or None)
        elif self.provider in ("openai", "deepseek", "zhipu"):
            base_url = cfg.base_url or "https://api.openai.com/v1"
            self._client = AsyncOpenAI(api_key=cfg.api_key or "sk-placeholder", base_url=base_url)
        else:
            raise ValueError(f"不支持的provider: {self.provider}")

    async def chat(
        self,
        messages: list[dict[str, str]],
        system: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> str:
        """调用LLM，返回文本响应."""
        temp = temperature if temperature is not None else self.config.temperature
        tokens = max_tokens or self.config.max_tokens

        start = time.monotonic()
        self._stats["calls"] += 1

        try:
            if self.provider == "anthropic":
                result = await self._call_anthropic(messages, system, temp, tokens)
            else:
                result = await self._call_openai_compat(messages, system, temp, tokens, json_mode)

            elapsed = (time.monotonic() - start) * 1000
            self._stats["total_cost_ms"] += int(elapsed)
            logger.debug("LLM调用完成: %s/%s (%.0fms)", self.provider, self.config.model, elapsed)
            return result
        except Exception as e:
            self._stats["errors"] += 1
            logger.error("LLM调用失败: %s/%s: %s", self.provider, self.config.model, e)
            raise

    async def _call_anthropic(
        self, messages: list[dict[str, str]], system: str, temperature: float, max_tokens: int
    ) -> str:
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": messages,
        }
        if system:
            kwargs["system"] = system
        resp = await self._client.messages.create(**kwargs)
        text = resp.content[0].text
        self._stats["tokens_in"] += resp.usage.input_tokens
        self._stats["tokens_out"] += resp.usage.output_tokens
        return text

    async def _call_openai_compat(
        self,
        messages: list[dict[str, str]],
        system: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> str:
        full_messages = []
        if system:
            full_messages.append({"role": "system", "content": system})
        full_messages.extend(messages)

        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": full_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        resp = await self._client.chat.completions.create(**kwargs)
        text = resp.choices[0].message.content or ""
        if resp.usage:
            self._stats["tokens_in"] += resp.usage.prompt_tokens
            self._stats["tokens_out"] += resp.usage.completion_tokens
        return text

    @property
    def stats(self) -> dict[str, int]:
        return dict(self._stats)


class DemoModelClient(ModelClient):
    """演示模式客户端 - 无需API Key，返回预设响应."""

    def __init__(self, config: ModelConfig | None = None) -> None:
        if config is None:
            config = ModelConfig(provider="demo", model="demo-v1")
        self.config = config
        self.provider = "demo"
        self._stats = {"calls": 0, "tokens_in": 0, "tokens_out": 0, "errors": 0, "total_cost_ms": 0}

    def _init_client(self) -> None:
        pass

    async def chat(
        self,
        messages: list[dict[str, str]],
        system: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> str:
        import json

        self._stats["calls"] += 1
        last_msg = messages[-1]["content"] if messages else ""

        # 根据消息内容智能返回不同demo响应
        if "分析" in last_msg or "需求" in last_msg:
            return json.dumps({
                "title": "用户管理系统重构",
                "description": "将现有强耦合的用户管理模块重构为分层架构",
                "priority": "high",
                "acceptance_criteria": [
                    "用户CRUD操作正常",
                    "解耦数据访问层",
                    "单元测试覆盖率达80%"
                ],
                "technical_components": [
                    {"name": "UserRepository", "description": "数据访问层", "dependencies": ["database"], "risk_level": "medium"},
                    {"name": "UserService", "description": "业务逻辑层", "dependencies": ["UserRepository"], "risk_level": "low"},
                    {"name": "UserValidator", "description": "输入验证", "dependencies": [], "risk_level": "low"},
                ],
                "impact_analysis": {
                    "affected_files": ["user_manager.py"],
                    "new_files": ["user_repository.py", "user_service.py", "user_validator.py"],
                    "breaking_changes": []
                },
                "estimated_complexity": "medium",
                "suggested_approach": "采用Repository模式分离数据访问，Service层封装业务逻辑"
            }, ensure_ascii=False)

        if "重构" in last_msg or "方案" in last_msg:
            return json.dumps({
                "phases": [
                    {"name": "提取验证层", "description": "将验证逻辑提取为独立模块", "estimated_hours": 2},
                    {"name": "提取Repository层", "description": "将数据库操作提取为Repository模式", "estimated_hours": 4},
                    {"name": "重构Service层", "description": "整合业务逻辑到Service层", "estimated_hours": 3},
                ],
                "risks": [
                    {"risk": "现有测试不足", "mitigation": "先补充测试再重构"}
                ]
            }, ensure_ascii=False)

        if "测试" in last_msg:
            return '''"""自动生成的单元测试."""
import pytest

def test_create_user_with_valid_data():
    """测试创建有效用户."""
    manager = UserManager()
    user = manager.create_user({"name": "test", "email": "test@example.com"})
    assert user["name"] == "test"
    assert user["email"] == "test@example.com"
    assert user["role"] == "user"

def test_create_user_missing_name():
    """测试缺少用户名."""
    manager = UserManager()
    with pytest.raises(ValueError, match="Name"):
        manager.create_user({"email": "test@example.com"})

def test_create_user_duplicate_email():
    """测试重复邮箱."""
    manager = UserManager()
    manager.create_user({"name": "user1", "email": "dup@example.com"})
    with pytest.raises(ValueError, match="already exists"):
        manager.create_user({"name": "user2", "email": "dup@example.com"})

def test_find_users_by_role():
    """测试按角色查询."""
    manager = UserManager()
    manager.create_user({"name": "admin", "email": "admin@example.com", "role": "admin"})
    manager.create_user({"name": "user", "email": "user@example.com", "role": "user"})
    result = manager.find_users({"role": "admin"})
    assert len(result) == 1
    assert result[0]["role"] == "admin"
'''

        if "修复" in last_msg or "错误" in last_msg:
            return '''"""修复后的代码."""

class UserManager:
    """重构后的用户管理器."""
    def __init__(self):
        self._users: dict[int, dict] = {}
        self._email_index: dict[str, int] = {}
        self._next_id: int = 1

    def create_user(self, data: dict) -> dict:
        name = data.get("name", "").strip()
        email = data.get("email", "").strip().lower()
        if not name:
            raise ValueError("Name required")
        if not email or "@" not in email:
            raise ValueError("Invalid email")
        if email in self._email_index:
            raise ValueError("Email already exists")
        user = {
            "id": self._next_id,
            "name": name,
            "email": email,
            "role": data.get("role", "user"),
        }
        self._users[self._next_id] = user
        self._email_index[email] = self._next_id
        self._next_id += 1
        return dict(user)
'''

        return "// demo response"


def create_client(config: ModelConfig, demo: bool = False) -> ModelClient:
    """工厂方法：创建模型客户端."""
    if demo or not config.api_key:
        logger.info("使用演示模式客户端 (provider=%s)", config.provider)
        return DemoModelClient(config)
    return ModelClient(config)
