"""架构师Agent - 利用AST引擎进行全局扫描，生成重构方案."""

from __future__ import annotations

import logging
from typing import Any

from multi_agent_refactor.core.agent_base import BaseAgent
from multi_agent_refactor.core.event_bus import Event, EventBus, EventType
from multi_agent_refactor.core.model_client import ModelClient
from multi_agent_refactor.analysis.ast_engine import StaticAnalysisEngine

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是一个资深软件架构师。
基于代码扫描结果生成详细的重构方案，包括分阶段计划、风险评估和具体的代码修改指令。
始终以JSON格式返回结果。"""


class ArchitectAgent(BaseAgent):
    """架构师Agent（Claude）- 利用AST引擎全局扫描，生成长链路重构方案."""

    def __init__(self, model_client: ModelClient, event_bus: EventBus) -> None:
        super().__init__(name="architect", model_client=model_client, event_bus=event_bus)
        self.ast_engine = StaticAnalysisEngine()

    async def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        """执行架构分析与重构方案生成."""
        target_path = task.get("target_path", ".")
        analysis_report = task.get("analysis_report", {})
        requirements = task.get("requirements", "")

        # 1. AST静态扫描
        await self.event_bus.emit(Event(type=EventType.SCAN_STARTED, source=self.name, data={"path": target_path}))
        scan_result = self.ast_engine.analyze_directory(target_path)
        await self.event_bus.emit(Event(
            type=EventType.SCAN_COMPLETED, source=self.name,
            data={"total_files": scan_result["total_files"], "smells": scan_result["total_smells"]},
        ))

        # 2. 构建调用图
        await self.event_bus.emit(Event(type=EventType.CALL_GRAPH_BUILT, source=self.name, data={"nodes": len(scan_result["dependency_graph"])}))

        # 3. 基于扫描结果生成重构方案
        plan = await self._generate_refactor_plan(scan_result, analysis_report, requirements)

        # 4. 生成具体修改指令
        commands = await self._generate_refactor_commands(scan_result, plan)

        await self.event_bus.emit(Event(type=EventType.REFACTOR_PLAN_GENERATED, source=self.name, data={"phases": len(plan.get("phases", []))}))

        self._task_count += 1
        return {
            "scan_result": scan_result,
            "refactor_plan": plan,
            "refactor_commands": commands,
        }

    async def _generate_refactor_plan(self, scan_result: dict, analysis_report: dict, requirements: str) -> dict[str, Any]:
        """生成重构方案."""
        smells_summary = {}
        for smell in scan_result.get("code_smells", []):
            t = smell["type"]
            smells_summary[t] = smells_summary.get(t, 0) + 1

        prompt = f"""基于以下代码扫描结果，生成分阶段重构方案：

扫描摘要:
- 文件数: {scan_result['total_files']}
- 语言分布: {scan_result['languages']}
- 代码异味: {smells_summary}
- 复杂度热点: {scan_result['complexity_hotspots'][:5]}
- 调用图节点数: {len(scan_result['dependency_graph'])}

需求分析: {analysis_report.get('title', 'N/A')}
用户需求: {requirements}

返回JSON:
{{
  "title": "重构方案标题",
  "phases": [
    {{"name": "阶段名", "description": "描述", "tasks": ["具体任务"], "estimated_hours": 4, "risk": "low"}}
  ],
  "risks": [{{"risk": "风险描述", "probability": "low|medium|high", "mitigation": "缓解措施"}}],
  "success_criteria": ["成功标准"]
}}"""

        return await self.llm_json(prompt, system=SYSTEM_PROMPT)

    async def _generate_refactor_commands(self, scan_result: dict, plan: dict) -> list[dict[str, Any]]:
        """生成具体的代码修改指令."""
        if not scan_result.get("complexity_hotspots"):
            return []

        top_files = scan_result["complexity_hotspots"][:5]
        commands = []

        for hotspot in top_files:
            file_details = None
            for fd in scan_result.get("file_details", []):
                if fd["path"] == hotspot["file"]:
                    file_details = fd
                    break

            prompt = f"""为以下文件生成重构代码指令：

文件: {hotspot['file']}
复杂度: {hotspot['complexity']}
详情: {file_details}

返回JSON:
{{
  "file": "{hotspot['file']}",
  "actions": [
    {{"type": "extract_method|rename|split_class|add_validation", "description": "具体操作", "target": "目标代码块"}}
  ],
  "new_code": "重构后的关键代码片段",
  "test_hint": "建议的测试点"
}}"""

            cmd = await self.llm_json(prompt, system=SYSTEM_PROMPT)
            commands.append(cmd)

        return commands
