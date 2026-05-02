"""分析师Agent - 需求解析，将非结构化需求转化为结构化技术拆解文档."""

from __future__ import annotations

import logging
from typing import Any

from multi_agent_refactor.core.agent_base import BaseAgent
from multi_agent_refactor.core.event_bus import Event, EventBus, EventType
from multi_agent_refactor.core.model_client import ModelClient
from multi_agent_refactor.core.protocol import AnalysisReport

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是一个资深的技术架构分析师。
你的职责是将非结构化的产品需求或Bug描述转化为结构化的技术拆解文档。
分析时要考虑到代码依赖关系、测试影响、风险评估。
始终以JSON格式返回结果。"""


class AnalystAgent(BaseAgent):
    """分析师Agent（GLM）- 精准解析中文需求为结构化技术文档."""

    def __init__(self, model_client: ModelClient, event_bus: EventBus) -> None:
        super().__init__(name="analyst", model_client=model_client, event_bus=event_bus)

    async def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        """执行需求分析."""
        requirement = task.get("requirement", "")
        req_type = task.get("type", "feature")
        context = task.get("context", {})

        # 1. 解析需求
        analysis = await self._parse_requirement(requirement, req_type)

        # 2. 如果有扫描上下文，做影响分析
        if context.get("scan_result"):
            analysis = await self._enrich_with_scan_context(analysis, context["scan_result"])

        # 3. 生成重构任务清单
        tasks = await self._generate_tasks(analysis)

        result = {**analysis, "tasks": tasks}

        await self.event_bus.emit(Event(
            type=EventType.REQUIREMENT_PARSED,
            source=self.name,
            data={"title": result.get("title", ""), "task_count": len(tasks)},
        ))

        self._task_count += 1
        return result

    async def _parse_requirement(self, requirement: str, req_type: str) -> dict[str, Any]:
        """解析需求为结构化文档."""
        prompt = f"""请将以下{req_type}描述转化为结构化的技术拆解文档：

---
{requirement}
---

返回JSON格式：
{{
  "title": "需求简明标题",
  "description": "详细技术描述",
  "requirement_type": "{req_type}",
  "priority": "high|medium|low",
  "acceptance_criteria": ["验收标准1", "验收标准2"],
  "technical_components": [
    {{"name": "组件名", "description": "描述", "dependencies": ["依赖"], "risk_level": "high|medium|low"}}
  ],
  "impact_analysis": {{
    "affected_files": ["可能影响的文件"],
    "new_files": ["需要新建的文件"],
    "breaking_changes": ["不兼容变更"]
  }},
  "estimated_complexity": "low|medium|high",
  "suggested_approach": "建议的实现方法"
}}"""

        return await self.llm_json(prompt, system=SYSTEM_PROMPT)

    async def _enrich_with_scan_context(self, analysis: dict[str, Any], scan_result: dict) -> dict[str, Any]:
        """结合静态扫描结果丰富分析."""
        prompt = f"""基于以下已有的技术分析和代码扫描结果，补充影响分析：

技术分析:
{analysis}

代码扫描摘要:
- 总文件数: {scan_result.get('total_files', 0)}
- 代码异味: {len(scan_result.get('code_smells', []))}个
- 复杂度热点: {scan_result.get('complexity_hotspots', [])}
- 依赖关系: {list(scan_result.get('dependency_graph', {}).keys())[:20]}

请补充返回JSON：
{{
  "refined_affected_files": ["精确的影响文件列表"],
  "dependency_chain": ["受影响的依赖链"],
  "risk_assessment": "风险评估说明",
  "additional_tasks": ["补充的任务"]
}}"""

        enrichment = await self.llm_json(prompt, system=SYSTEM_PROMPT)
        analysis["enrichment"] = enrichment
        return analysis

    async def _generate_tasks(self, analysis: dict[str, Any]) -> list[dict[str, Any]]:
        """生成可执行的重构任务清单."""
        prompt = f"""基于以下分析文档，生成详细的重构任务清单：

标题: {analysis.get('title', '')}
复杂度: {analysis.get('estimated_complexity', 'medium')}
组件: {analysis.get('technical_components', [])}
方案: {analysis.get('suggested_approach', '')}

返回JSON数组，每个任务：
{{
  "id": "task-001",
  "title": "任务标题",
  "description": "详细描述",
  "type": "refactor|test|verify",
  "target_files": ["目标文件"],
  "priority": 1-10,
  "dependencies": ["依赖任务ID"],
  "estimated_hours": 2
}}

按优先级排序，确保任务可独立执行。"""

        result = await self.llm_json(prompt, system=SYSTEM_PROMPT)
        return result if isinstance(result, list) else result.get("tasks", [])
