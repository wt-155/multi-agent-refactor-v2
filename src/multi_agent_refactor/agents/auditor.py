"""审计员Agent - 可视化监控与Human-in-the-loop确认."""

from __future__ import annotations

import logging
from typing import Any

from multi_agent_refactor.core.agent_base import BaseAgent
from multi_agent_refactor.core.event_bus import Event, EventBus, EventType
from multi_agent_refactor.core.model_client import ModelClient
from multi_agent_refactor.core.protocol import AuditReview

logger = logging.getLogger(__name__)


class AuditorAgent(BaseAgent):
    """审计员Agent - 代码质量审查、重构结果验证、人机协作确认."""

    def __init__(self, model_client: ModelClient, event_bus: EventBus) -> None:
        super().__init__(name="auditor", model_client=model_client, event_bus=event_bus)
        self.reviews: list[dict[str, Any]] = []
        self._review_counter = 0

    async def start(self) -> None:
        """启动时注册全局事件监听."""
        await super().start()
        # 监听所有关键事件用于审计日志
        self.event_bus.on_all(self._audit_event_handler)

    async def _audit_event_handler(self, event: Event) -> None:
        """全局事件审计处理."""
        if event.source == self.name:
            return  # 不审计自己
        logger.debug("[审计] 记录事件: %s", event)

    async def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        """执行审计任务."""
        action = task.get("action", "review_refactor")

        if action == "review_refactor":
            return await self._review_refactor(task)
        elif action == "review_tests":
            return await self._review_tests(task)
        elif action == "review_code_quality":
            return await self._review_code_quality(task)
        elif action == "final_audit":
            return await self._final_audit(task)

        self._task_count += 1
        return {"status": "unknown_action"}

    async def _review_refactor(self, task: dict[str, Any]) -> dict[str, Any]:
        """审查重构结果."""
        files_written = task.get("files_written", [])
        scan_result = task.get("scan_result", {})

        self._review_counter += 1
        review_id = f"REV-{self._review_counter:04d}"

        prompt = f"""请审查以下重构操作的结果：

修改的文件: {[f.get('file', '') for f in files_written]}
原始代码异味数: {len(scan_result.get('code_smells', []))}
原始复杂度热点: {scan_result.get('complexity_hotspots', [])[:3]}

请评估并返回JSON：
{{
  "verdict": "approved|needs_attention|rejected",
  "quality_score": 0-100,
  "findings": [
    {{"severity": "high|medium|low", "message": "发现描述", "file": "相关文件"}}
  ],
  "recommendations": ["建议1", "建议2"],
  "summary": "总结评价"
}}"""

        result = await self.llm_json(prompt, system="你是代码质量审计员。严格评估重构结果的质量和安全性。")

        review = {
            "id": review_id,
            "type": "refactor_review",
            "status": result.get("verdict", "needs_attention"),
            "quality_score": result.get("quality_score", 0),
            "findings": result.get("findings", []),
            "recommendations": result.get("recommendations", []),
            "summary": result.get("summary", ""),
        }
        self.reviews.append(review)

        event_type = EventType.AUDIT_APPROVED if review["status"] == "approved" else EventType.AUDIT_REJECTED
        await self.event_bus.emit(Event(type=event_type, source=self.name, data={"review_id": review_id, "verdict": review["status"]}))

        self._task_count += 1
        return review

    async def _review_tests(self, task: dict[str, Any]) -> dict[str, Any]:
        """审查测试覆盖率."""
        test_results = task.get("test_results", {})
        coverage = task.get("coverage", 0)

        self._review_counter += 1
        review_id = f"REV-{self._review_counter:04d}"

        review = {
            "id": review_id,
            "type": "test_review",
            "coverage": coverage,
            "status": "approved" if coverage >= 80 else "needs_attention",
            "passed": test_results.get("passed", 0),
            "failed": test_results.get("failed", 0),
            "total": test_results.get("total", 0),
        }
        self.reviews.append(review)
        self._task_count += 1
        return review

    async def _review_code_quality(self, task: dict[str, Any]) -> dict[str, Any]:
        """代码质量评分."""
        file_path = task.get("file", "")
        code = task.get("code", "")

        prompt = f"""评估以下代码的质量：

文件: {file_path}
代码:
```python
{code[:2000]}
```

返回JSON:
{{
  "score": 0-100,
  "maintainability": "high|medium|low",
  "issues": ["问题1", "问题2"],
  "strengths": ["优点1"]
}}"""

        result = await self.llm_json(prompt, system="你是代码质量评审专家。")
        self._task_count += 1
        return result

    async def _final_audit(self, task: dict[str, Any]) -> dict[str, Any]:
        """最终审计报告."""
        pipeline_result = task.get("pipeline_result", {})

        total_reviews = len(self.reviews)
        approved = len([r for r in self.reviews if r.get("status") == "approved"])
        avg_score = (
            sum(r.get("quality_score", 0) for r in self.reviews) / total_reviews
            if total_reviews else 0
        )

        report = {
            "total_reviews": total_reviews,
            "approved": approved,
            "rejected": total_reviews - approved,
            "average_quality_score": round(avg_score, 1),
            "overall_verdict": "approved" if approved / max(total_reviews, 1) >= 0.7 else "needs_attention",
            "reviews": self.reviews,
        }
        self._task_count += 1
        return report

    def get_pending_reviews(self) -> list[dict[str, Any]]:
        """获取待人工审核的项目."""
        return [r for r in self.reviews if r.get("status") == "needs_attention"]
