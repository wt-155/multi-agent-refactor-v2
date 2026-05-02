"""全局配置管理."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, Field


class ModelConfig(BaseModel):
    """单个模型的配置."""
    provider: str = "openai"
    model: str = ""
    api_key: str = ""
    base_url: str = ""
    max_tokens: int = 4096
    temperature: float = 0.1
    timeout: int = 120


class AgentConfig(BaseModel):
    """Agent集群配置."""
    analyst: ModelConfig = Field(default_factory=lambda: ModelConfig(
        provider="zhipu", model="glm-4-plus", base_url="https://open.bigmodel.cn/api/paas/v4",
    ))
    architect: ModelConfig = Field(default_factory=lambda: ModelConfig(
        provider="anthropic", model="claude-sonnet-4-20250514",
    ))
    executor: ModelConfig = Field(default_factory=lambda: ModelConfig(
        provider="deepseek", model="deepseek-chat", base_url="https://api.deepseek.com/v1",
    ))
    auditor: ModelConfig = Field(default_factory=lambda: ModelConfig(
        provider="openai", model="gpt-4o-mini",
    ))


class TestConfig(BaseModel):
    """测试配置."""
    framework: str = "pytest"
    coverage_threshold: int = 80
    max_heal_retries: int = 3
    test_timeout: int = 120


class GitConfig(BaseModel):
    """Git配置."""
    auto_commit: bool = True
    commit_prefix: str = "[mar]"
    branch_prefix: str = "refactor/"


class WebConfig(BaseModel):
    """Web面板配置."""
    host: str = "127.0.0.1"
    port: int = 8765
    enabled: bool = True


class SystemConfig(BaseModel):
    """系统全局配置."""
    agents: AgentConfig = Field(default_factory=AgentConfig)
    testing: TestConfig = Field(default_factory=TestConfig)
    git: GitConfig = Field(default_factory=GitConfig)
    web: WebConfig = Field(default_factory=WebConfig)
    working_directory: str = "."
    log_level: str = "INFO"
    max_concurrent_agents: int = 4
    enable_demo_mode: bool = False


def load_config(config_path: Optional[str] = None) -> SystemConfig:
    """加载配置，优先级：环境变量 > 配置文件 > 默认值."""
    config = SystemConfig()

    # 从文件加载
    if config_path is None:
        candidates = [
            Path("config.yaml"),
            Path("config.yml"),
            Path(".mar/config.yaml"),
        ]
        for c in candidates:
            if c.exists():
                config_path = str(c)
                break

    if config_path and Path(config_path).exists():
        with open(config_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        config = SystemConfig(**data)

    # 环境变量覆盖
    _env_map = {
        "CLAUDE_API_KEY": ("agents", "architect", "api_key"),
        "DEEPSEEK_API_KEY": ("agents", "executor", "api_key"),
        "GLM_API_KEY": ("agents", "analyst", "api_key"),
        "OPENAI_API_KEY": ("agents", "auditor", "api_key"),
        "MAR_LOG_LEVEL": ("log_level",),
        "MAR_DEMO_MODE": ("enable_demo_mode",),
    }
    for env_var, path in _env_map.items():
        val = os.environ.get(env_var)
        if val:
            obj = config
            for attr in path[:-1]:
                obj = getattr(obj, attr)
            final_attr = path[-1]
            if final_attr == "enable_demo_mode":
                val = val.lower() in ("1", "true", "yes")
            setattr(obj, final_attr, val)

    return config
