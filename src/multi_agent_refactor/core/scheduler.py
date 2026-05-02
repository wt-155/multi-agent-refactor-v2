"""并行Agent调度器 - 基于DAG的任务并行调度."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine

logger = logging.getLogger(__name__)


@dataclass
class TaskNode:
    """DAG任务节点."""
    id: str
    agent_name: str
    action: str
    params: dict[str, Any] = field(default_factory=dict)
    dependencies: list[str] = field(default_factory=list)
    status: str = "pending"  # pending | running | done | failed
    result: Any = None
    error: str = ""
    start_time: float = 0
    end_time: float = 0
    retries: int = 0
    max_retries: int = 2


class DAGScheduler:
    """DAG调度器 - 基于依赖关系并行执行Agent任务."""

    def __init__(self, max_concurrency: int = 4) -> None:
        self.max_concurrency = max_concurrency
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._tasks: dict[str, TaskNode] = {}
        self._executors: dict[str, Callable[..., Coroutine[Any, Any, Any]]] = {}

    def register_executor(self, agent_name: str, executor: Callable[..., Coroutine[Any, Any, Any]]) -> None:
        """注册Agent执行器."""
        self._executors[agent_name] = executor

    def add_task(self, task: TaskNode) -> None:
        """添加任务节点."""
        self._tasks[task.id] = task

    def _get_ready_tasks(self) -> list[TaskNode]:
        """获取所有依赖已满足的待执行任务."""
        ready = []
        for task in self._tasks.values():
            if task.status != "pending":
                continue
            deps_met = all(
                self._tasks.get(dep) and self._tasks[dep].status == "done"
                for dep in task.dependencies
            )
            if deps_met:
                ready.append(task)
        return ready

    def _get_dependency_results(self, task: TaskNode) -> dict[str, Any]:
        """收集依赖任务的结果."""
        results = {}
        for dep_id in task.dependencies:
            dep = self._tasks.get(dep_id)
            if dep and dep.result is not None:
                results[dep_id] = dep.result
        return results

    async def _execute_task(self, task: TaskNode) -> None:
        """执行单个任务."""
        executor = self._executors.get(task.agent_name)
        if not executor:
            task.status = "failed"
            task.error = f"No executor registered for agent: {task.agent_name}"
            return

        task.status = "running"
        task.start_time = time.monotonic()

        try:
            async with self._semaphore:
                # 注入依赖结果
                dep_results = self._get_dependency_results(task)
                params = {**task.params, "_dependency_results": dep_results}

                task.result = await executor(params)
                task.status = "done"

        except Exception as e:
            task.retries += 1
            if task.retries < task.max_retries:
                task.status = "pending"  # 重试
                logger.warning("任务 %s 失败，将重试 (%d/%d): %s", task.id, task.retries, task.max_retries, e)
            else:
                task.status = "failed"
                task.error = str(e)
                logger.error("任务 %s 最终失败: %s", task.id, e)
        finally:
            task.end_time = time.monotonic()

    async def run(self) -> dict[str, Any]:
        """执行整个DAG，直到所有任务完成或无法继续."""
        start = time.monotonic()
        logger.info("DAG调度器启动: %d 个任务, 最大并发 %d", len(self._tasks), self.max_concurrency)

        iteration = 0
        while True:
            iteration += 1
            ready = self._get_ready_tasks()

            if not ready:
                # 检查是否有仍在运行的任务
                running = [t for t in self._tasks.values() if t.status == "running"]
                if not running:
                    break  # 全部完成
                await asyncio.sleep(0.1)
                continue

            # 并发执行所有就绪任务
            tasks = [asyncio.create_task(self._execute_task(t)) for t in ready]
            await asyncio.gather(*tasks, return_exceptions=True)

            # 检查是否有失败导致无法继续
            failed = [t for t in self._tasks.values() if t.status == "failed"]
            if failed:
                # 检查后续任务是否都依赖于失败任务
                blocked = all(
                    any(dep in {f.id for f in failed} for dep in t.dependencies)
                    for t in self._tasks.values()
                    if t.status == "pending"
                )
                if blocked:
                    logger.error("存在失败任务且阻塞后续执行，终止调度")
                    break

        elapsed = time.monotonic() - start
        return self._build_report(elapsed)

    def _build_report(self, elapsed: float) -> dict[str, Any]:
        """构建调度报告."""
        done = [t for t in self._tasks.values() if t.status == "done"]
        failed = [t for t in self._tasks.values() if t.status == "failed"]

        task_details = []
        for task in self._tasks.values():
            task_details.append({
                "id": task.id,
                "agent": task.agent_name,
                "status": task.status,
                "duration_ms": round((task.end_time - task.start_time) * 1000) if task.start_time else 0,
                "retries": task.retries,
                "error": task.error,
            })

        return {
            "total_tasks": len(self._tasks),
            "completed": len(done),
            "failed": len(failed),
            "elapsed_seconds": round(elapsed, 2),
            "max_concurrency": self.max_concurrency,
            "tasks": task_details,
            "success": len(failed) == 0,
        }


class PipelineBuilder:
    """构建Agent执行流水线的便捷工具."""

    def __init__(self, scheduler: DAGScheduler) -> None:
        self.scheduler = scheduler
        self._counter = 0

    def add(self, agent_name: str, action: str, params: dict[str, Any] | None = None, depends_on: list[str] | None = None) -> str:
        """添加一个任务到流水线."""
        self._counter += 1
        task_id = f"step-{self._counter:03d}"
        task = TaskNode(
            id=task_id,
            agent_name=agent_name,
            action=action,
            params=params or {},
            dependencies=depends_on or [],
        )
        self.scheduler.add_task(task)
        return task_id

    def parallel(self, tasks: list[tuple[str, str, dict[str, Any] | None]]) -> list[str]:
        """添加一组并行任务（无依赖）."""
        ids = []
        for agent_name, action, params in tasks:
            ids.append(self.add(agent_name, action, params))
        return ids

    def sequential(self, chain: list[tuple[str, str, dict[str, Any] | None]]) -> list[str]:
        """添加一组顺序任务（链式依赖）."""
        ids = []
        prev_ids: list[str] = []
        for agent_name, action, params in chain:
            task_id = self.add(agent_name, action, params, depends_on=prev_ids if prev_ids else None)
            ids.append(task_id)
            prev_ids = [task_id]
        return ids
