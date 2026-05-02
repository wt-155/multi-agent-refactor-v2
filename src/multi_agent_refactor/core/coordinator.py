"""核心协调器 - 编排多Agent协作，驱动完整重构闭环."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

from multi_agent_refactor.config import SystemConfig
from multi_agent_refactor.core.event_bus import Event, EventBus, EventType
from multi_agent_refactor.core.heal_engine import HealEngine
from multi_agent_refactor.core.model_client import ModelClient, create_client
from multi_agent_refactor.utils.perf_tracker import PerformanceTracker
from multi_agent_refactor.agents.analyst import AnalystAgent
from multi_agent_refactor.agents.architect import ArchitectAgent
from multi_agent_refactor.agents.executor import ExecutorAgent
from multi_agent_refactor.agents.auditor import AuditorAgent

logger = logging.getLogger(__name__)


class Coordinator:
    """核心协调器 - 编排 需求解析 -> 静态扫描 -> TDD护航 -> 执行重构 -> 自愈修复 -> 审计."""

    def __init__(self, config: SystemConfig, demo: bool = False) -> None:
        self.config = config
        self.demo = demo
        self.event_bus = EventBus()

        # 创建模型客户端
        self._clients: dict[str, ModelClient] = {}
        agent_configs = {
            "analyst": config.agents.analyst,
            "architect": config.agents.architect,
            "executor": config.agents.executor,
            "auditor": config.agents.auditor,
        }
        for name, cfg in agent_configs.items():
            self._clients[name] = create_client(cfg, demo=demo)

        # 初始化Agent
        self.analyst = AnalystAgent(self._clients["analyst"], self.event_bus)
        self.architect = ArchitectAgent(self._clients["architect"], self.event_bus)
        self.executor = ExecutorAgent(self._clients["executor"], self.event_bus)
        self.auditor = AuditorAgent(self._clients["auditor"], self.event_bus)

        # 自愈引擎
        self.heal_engine = HealEngine(self.event_bus, max_retries=config.testing.max_heal_retries)

        # 性能追踪
        self.perf_tracker = PerformanceTracker()

        # 状态
        self._running = False
        self._pipeline_log: list[dict[str, Any]] = []

    async def start(self) -> None:
        """启动所有Agent."""
        self._running = True
        await self.event_bus.emit(Event(type=EventType.SYSTEM_START, source="coordinator", data={}))

        for agent in [self.analyst, self.architect, self.executor, self.auditor]:
            await agent.start()

        logger.info("协调器已启动，%d个Agent就绪", 4)

    async def stop(self) -> None:
        """停止所有Agent."""
        self._running = False
        for agent in [self.auditor, self.executor, self.architect, self.analyst]:
            await agent.stop()

        await self.event_bus.emit(Event(type=EventType.SYSTEM_STOP, source="coordinator", data={}))
        logger.info("协调器已停止")

    async def execute_full_pipeline(self, requirement: str, target_path: str, req_type: str = "feature") -> dict[str, Any]:
        """执行完整的六阶段重构闭环."""
        pipeline_id = f"pipeline-{int(time.time())}"
        start_time = time.time()

        # 性能追踪开始
        perf = self.perf_tracker.start_pipeline(pipeline_id)

        logger.info("=" * 60)
        logger.info("启动完整流程: %s", pipeline_id)
        logger.info("=" * 60)

        result: dict[str, Any] = {
            "pipeline_id": pipeline_id,
            "phases": {},
            "success": False,
        }

        try:
            # === Phase 1: 需求解析 ===
            logger.info("[Phase 1/6] 需求解析...")
            phase_start = time.time()
            analysis = await self.analyst.execute({
                "requirement": requirement,
                "type": req_type,
            })
            result["phases"]["analysis"] = analysis
            self.perf_tracker.record_phase("analysis", time.time() - phase_start)
            self._sync_agent_stats()

            # === Phase 2: 静态扫描 + 架构分析 ===
            logger.info("[Phase 2/6] 静态扫描与架构分析...")
            phase_start = time.time()
            arch_result = await self.architect.execute({
                "target_path": target_path,
                "analysis_report": analysis,
                "requirements": requirement,
            })
            self.perf_tracker.record_phase("architect", time.time() - phase_start)
            self._sync_agent_stats()
            result["phases"]["architect"] = {
                "scan_summary": {
                    "total_files": arch_result["scan_result"]["total_files"],
                    "languages": arch_result["scan_result"]["languages"],
                    "smells": arch_result["scan_result"]["total_smells"],
                    "high_severity_smells": arch_result["scan_result"]["high_severity_smells"],
                    "complexity_hotspots": arch_result["scan_result"]["complexity_hotspots"][:5],
                },
                "plan": arch_result["refactor_plan"],
            }

            # === Phase 3: 审计-审查重构方案 ===
            logger.info("[Phase 3/6] 重构方案审查...")
            phase_start = time.time()
            plan_review = await self.auditor.execute({
                "action": "review_code_quality",
                "file": "refactor_plan",
                "code": json.dumps(arch_result["refactor_plan"], ensure_ascii=False, indent=2),
            })
            result["phases"]["plan_review"] = plan_review
            self.perf_tracker.record_phase("plan_review", time.time() - phase_start)

            # === Phase 4: TDD护航 - 生成回归测试 ===
            logger.info("[Phase 4/6] TDD护航 - 生成回归测试...")
            phase_start = time.time()
            test_results = await self._generate_tdd_tests(target_path, arch_result["scan_result"])
            result["phases"]["tdd"] = test_results
            self.perf_tracker.record_phase("tdd", time.time() - phase_start)

            # === Phase 5: 执行重构 + 自愈循环 ===
            logger.info("[Phase 5/6] 执行重构与自愈修复...")
            phase_start = time.time()
            refactor_results = await self._execute_refactor_with_heal(
                target_path, arch_result["refactor_commands"], arch_result["scan_result"],
            )
            result["phases"]["execution"] = refactor_results
            self.perf_tracker.record_phase("execution", time.time() - phase_start)

            # === Phase 6: 最终审计 ===
            logger.info("[Phase 6/6] 最终审计...")
            phase_start = time.time()
            final_audit = await self.auditor.execute({
                "action": "final_audit",
                "pipeline_result": result,
            })
            result["phases"]["final_audit"] = final_audit
            self.perf_tracker.record_phase("final_audit", time.time() - phase_start)

            # 判定整体成功
            result["success"] = final_audit.get("overall_verdict") == "approved"

        except Exception as e:
            logger.error("流程执行失败: %s", e, exc_info=True)
            result["error"] = str(e)

        # 结束性能追踪
        self._sync_agent_stats()
        self.perf_tracker.end_pipeline()

        elapsed = time.time() - start_time
        result["elapsed_seconds"] = round(elapsed, 1)
        result["summary"] = self._build_summary(result)
        result["performance"] = self.perf_tracker.get_summary()

        logger.info("=" * 60)
        logger.info("流程完成: %s (%.1fs) 状态: %s",
                     pipeline_id, elapsed, "成功" if result["success"] else "需关注")
        logger.info("=" * 60)

        return result

    async def scan_only(self, target_path: str) -> dict[str, Any]:
        """仅执行静态扫描."""
        logger.info("执行静态扫描: %s", target_path)
        from multi_agent_refactor.analysis.ast_engine import StaticAnalysisEngine
        engine = StaticAnalysisEngine()
        return engine.analyze_directory(target_path)

    async def analyze_only(self, requirement: str, req_type: str = "feature") -> dict[str, Any]:
        """仅执行需求分析."""
        return await self.analyst.execute({"requirement": requirement, "type": req_type})

    async def _generate_tdd_tests(self, target_path: str, scan_result: dict) -> list[dict[str, Any]]:
        """为热点文件生成回归测试."""
        results = []
        hotspots = scan_result.get("complexity_hotspots", [])[:5]

        for hotspot in hotspots:
            file_path = Path(target_path) / hotspot["file"]
            if not file_path.exists():
                continue

            source_code = file_path.read_text(encoding="utf-8", errors="replace")
            test_result = await self.executor.execute({
                "action": "generate_tests",
                "target_file": str(file_path),
                "source_code": source_code[:3000],
                "context": f"复杂度: {hotspot['complexity']}",
            })
            results.append(test_result)

        return results

    async def _execute_refactor_with_heal(
        self, target_path: str, commands: list[dict], scan_result: dict,
    ) -> list[dict[str, Any]]:
        """执行重构并进入自愈循环."""
        results = []

        for cmd in commands[:10]:  # 限制单次处理数量
            file_path = cmd.get("file", "")
            if not file_path:
                continue

            full_path = Path(target_path) / file_path
            if not full_path.exists():
                continue

            original_code = full_path.read_text(encoding="utf-8", errors="replace")
            instructions = "; ".join(a.get("description", "") for a in cmd.get("actions", []))

            # 执行重构
            refactor_result = await self.executor.execute({
                "action": "apply_refactor",
                "file": str(full_path),
                "original_code": original_code,
                "instructions": instructions,
            })

            # 查找对应的测试文件
            test_file = str(full_path).replace("/src/", "/tests/test_").replace("\\src\\", "\\tests\\test_")

            # 自愈循环
            heal_result = {"healed": 0, "attempts": 0, "final_passed": True}
            if Path(test_file).exists():
                heal_result = await self.heal_engine.heal_loop(
                    source_file=str(full_path),
                    test_file=test_file,
                    executor_agent=self.executor,
                    cwd=target_path,
                )

            # 审计
            audit = await self.auditor.execute({
                "action": "review_refactor",
                "files_written": refactor_result.get("files_written", []),
                "scan_result": scan_result,
            })

            results.append({
                "file": file_path,
                "refactor": refactor_result,
                "heal": heal_result,
                "audit": audit,
            })

        return results

    def _build_summary(self, result: dict) -> dict[str, Any]:
        """构建执行摘要."""
        phases = result.get("phases", {})
        exec_results = phases.get("execution", [])

        return {
            "pipeline_id": result.get("pipeline_id", ""),
            "elapsed_seconds": result.get("elapsed_seconds", 0),
            "success": result.get("success", False),
            "files_scanned": phases.get("architect", {}).get("scan_summary", {}).get("total_files", 0),
            "smells_found": phases.get("architect", {}).get("scan_summary", {}).get("smells", 0),
            "files_refactored": len(exec_results),
            "healed": sum(1 for r in exec_results if r.get("heal", {}).get("final_passed")),
            "audit_verdict": phases.get("final_audit", {}).get("overall_verdict", "N/A"),
            "quality_score": phases.get("final_audit", {}).get("average_quality_score", 0),
        }

    def get_agent_stats(self) -> dict[str, Any]:
        """获取所有Agent的状态统计."""
        return {
            "analyst": self.analyst.stats,
            "architect": self.architect.stats,
            "executor": self.executor.stats,
            "auditor": self.auditor.stats,
        }

    def _sync_agent_stats(self) -> None:
        """同步Agent的模型调用统计到性能追踪器."""
        agent_model_map = {
            "analyst": self.config.agents.analyst.model,
            "architect": self.config.agents.architect.model,
            "executor": self.config.agents.executor.model,
            "auditor": self.config.agents.auditor.model,
        }
        agents = {
            "analyst": self.analyst,
            "architect": self.architect,
            "executor": self.executor,
            "auditor": self.auditor,
        }
        for name, agent in agents.items():
            self.perf_tracker.update_agent_stats(
                agent_name=name,
                model=agent_model_map[name],
                stats={**agent.model_client.stats, "tasks_completed": agent._task_count},
            )
