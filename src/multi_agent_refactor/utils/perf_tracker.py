"""Agent性能追踪器 - 统计Token消耗、API成本、执行耗时."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# 各模型的每1K token价格（美元）
MODEL_COSTS: dict[str, dict[str, float]] = {
    "claude-sonnet-4-20250514": {"input": 0.003, "output": 0.015},
    "claude-3-opus-20240229": {"input": 0.015, "output": 0.075},
    "claude-3-sonnet-20240229": {"input": 0.003, "output": 0.015},
    "claude-3-haiku-20240307": {"input": 0.00025, "output": 0.00125},
    "deepseek-chat": {"input": 0.00014, "output": 0.00028},
    "deepseek-coder": {"input": 0.00014, "output": 0.00028},
    "glm-4-plus": {"input": 0.005, "output": 0.005},
    "glm-4": {"input": 0.001, "output": 0.001},
    "gpt-4o": {"input": 0.005, "output": 0.015},
    "gpt-4o-mini": {"input": 0.00015, "output": 0.0006},
}


@dataclass
class AgentPerformance:
    """单个Agent的性能数据."""
    agent_name: str
    model: str
    total_calls: int = 0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    total_cost_usd: float = 0.0
    total_time_ms: int = 0
    errors: int = 0
    tasks_completed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent_name,
            "model": self.model,
            "calls": self.total_calls,
            "tokens_in": self.total_tokens_in,
            "tokens_out": self.total_tokens_out,
            "cost_usd": round(self.total_cost_usd, 6),
            "time_ms": self.total_time_ms,
            "errors": self.errors,
            "tasks": self.tasks_completed,
            "avg_latency_ms": round(self.total_time_ms / max(self.total_calls, 1)),
        }


@dataclass
class PipelinePerformance:
    """一次完整Pipeline的性能数据."""
    pipeline_id: str
    start_time: datetime = field(default_factory=datetime.now)
    end_time: datetime | None = None
    agent_perfs: dict[str, AgentPerformance] = field(default_factory=dict)
    phases: dict[str, float] = field(default_factory=dict)  # phase -> elapsed seconds

    @property
    def total_cost(self) -> float:
        return sum(ap.total_cost_usd for ap in self.agent_perfs.values())

    @property
    def total_tokens(self) -> int:
        return sum(ap.total_tokens_in + ap.total_tokens_out for ap in self.agent_perfs.values())

    @property
    def total_time_seconds(self) -> float:
        if self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return 0


class PerformanceTracker:
    """全局性能追踪器."""

    def __init__(self) -> None:
        self._pipelines: list[PipelinePerformance] = []
        self._current: PipelinePerformance | None = None

    def start_pipeline(self, pipeline_id: str) -> PipelinePerformance:
        """开始追踪一个Pipeline."""
        perf = PipelinePerformance(pipeline_id=pipeline_id)
        self._pipelines.append(perf)
        self._current = perf
        return perf

    def end_pipeline(self) -> None:
        """结束当前Pipeline."""
        if self._current:
            self._current.end_time = datetime.now()

    def update_agent_stats(self, agent_name: str, model: str, stats: dict[str, int]) -> None:
        """更新Agent的性能数据."""
        if not self._current:
            return

        if agent_name not in self._current.agent_perfs:
            self._current.agent_perfs[agent_name] = AgentPerformance(
                agent_name=agent_name, model=model,
            )

        ap = self._current.agent_perfs[agent_name]
        ap.total_calls = stats.get("calls", 0)
        ap.total_tokens_in = stats.get("tokens_in", 0)
        ap.total_tokens_out = stats.get("tokens_out", 0)
        ap.total_time_ms = stats.get("total_cost_ms", 0)
        ap.errors = stats.get("errors", 0)
        ap.tasks_completed = stats.get("tasks_completed", 0)

        # 计算成本
        costs = MODEL_COSTS.get(model, {"input": 0.001, "output": 0.002})
        ap.total_cost_usd = (
            (ap.total_tokens_in / 1000) * costs["input"]
            + (ap.total_tokens_out / 1000) * costs["output"]
        )

    def record_phase(self, phase_name: str, elapsed_seconds: float) -> None:
        """记录一个阶段的耗时."""
        if self._current:
            self._current.phases[phase_name] = round(elapsed_seconds, 2)

    def get_summary(self) -> dict[str, Any]:
        """获取总体性能摘要."""
        if not self._pipelines:
            return {"message": "No pipelines recorded"}

        total_cost = sum(p.total_cost for p in self._pipelines)
        total_tokens = sum(p.total_tokens for p in self._pipelines)

        # 与单一Claude模型对比
        # 假设全部用Claude Sonnet的价格
        claude_cost_per_1k_in = 0.003
        claude_cost_per_1k_out = 0.015
        estimated_claude_cost = 0
        for p in self._pipelines:
            for ap in p.agent_perfs.values():
                estimated_claude_cost += (ap.total_tokens_in / 1000) * claude_cost_per_1k_in
                estimated_claude_cost += (ap.total_tokens_out / 1000) * claude_cost_per_1k_out

        savings_pct = (
            ((estimated_claude_cost - total_cost) / estimated_claude_cost * 100)
            if estimated_claude_cost > 0 else 0
        )

        return {
            "total_pipelines": len(self._pipelines),
            "total_cost_usd": round(total_cost, 6),
            "total_tokens": total_tokens,
            "estimated_claude_only_cost_usd": round(estimated_claude_cost, 6),
            "cost_savings_pct": round(savings_pct, 1),
            "agent_breakdown": {
                name: perf.to_dict()
                for p in self._pipelines
                for name, perf in p.agent_perfs.items()
            },
        }

    def save_report(self, path: str) -> None:
        """保存性能报告到文件."""
        report = {
            "generated_at": datetime.now().isoformat(),
            "summary": self.get_summary(),
            "pipelines": [
                {
                    "id": p.pipeline_id,
                    "start": p.start_time.isoformat(),
                    "end": p.end_time.isoformat() if p.end_time else None,
                    "total_cost": p.total_cost,
                    "total_tokens": p.total_tokens,
                    "phases": p.phases,
                    "agents": {n: a.to_dict() for n, a in p.agent_perfs.items()},
                }
                for p in self._pipelines
            ],
        }
        Path(path).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("性能报告已保存: %s", path)
