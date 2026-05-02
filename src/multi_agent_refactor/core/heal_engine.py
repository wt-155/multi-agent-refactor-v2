"""自愈引擎 - 测试失败后自动捕获错误并循环修复."""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

from multi_agent_refactor.core.event_bus import Event, EventBus, EventType

logger = logging.getLogger(__name__)


class HealEngine:
    """自愈引擎 - 运行测试 -> 捕获错误 -> 喂回模型 -> 重试，循环直到通过."""

    def __init__(self, event_bus: EventBus, max_retries: int = 3) -> None:
        self.event_bus = event_bus
        self.max_retries = max_retries

    async def run_tests(self, test_path: str, cwd: str = ".") -> dict[str, Any]:
        """运行pytest测试，返回结果."""
        await self.event_bus.emit(Event(type=EventType.TEST_STARTED, source="heal_engine", data={"test_path": test_path}))

        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "pytest", test_path, "-v", "--tb=short", "--no-header",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)

            stdout_text = stdout.decode("utf-8", errors="replace")
            stderr_text = stderr.decode("utf-8", errors="replace")
            combined = stdout_text + stderr_text

            passed = proc.returncode == 0

            # 解析pytest输出
            stats = self._parse_pytest_output(combined)

            if passed:
                await self.event_bus.emit(Event(
                    type=EventType.TEST_PASSED, source="heal_engine",
                    data={"test_path": test_path, "stats": stats},
                ))
            else:
                await self.event_bus.emit(Event(
                    type=EventType.TEST_FAILED, source="heal_engine",
                    data={"test_path": test_path, "stats": stats, "error": stderr_text[:500]},
                ))

            return {
                "passed": passed,
                "return_code": proc.returncode,
                "stdout": stdout_text,
                "stderr": stderr_text,
                "stats": stats,
            }

        except asyncio.TimeoutError:
            return {"passed": False, "return_code": -1, "stdout": "", "stderr": "测试超时(120s)", "stats": {}}
        except Exception as e:
            return {"passed": False, "return_code": -1, "stdout": "", "stderr": str(e), "stats": {}}

    async def heal_loop(
        self,
        source_file: str,
        test_file: str,
        executor_agent: Any,
        cwd: str = ".",
    ) -> dict[str, Any]:
        """自愈循环：测试 -> 失败 -> 修复 -> 重试."""
        await self.event_bus.emit(Event(type=EventType.HEAL_STARTED, source="heal_engine", data={"file": source_file}))

        # 先运行一次测试
        test_result = await self.run_tests(test_file, cwd=cwd)
        if test_result["passed"]:
            return {
                "healed": 0, "attempts": 0, "final_passed": True,
                "message": "初始测试即通过，无需自愈",
            }

        # 进入自愈循环
        for attempt in range(1, self.max_retries + 1):
            logger.info("[自愈] 第 %d/%d 次尝试修复: %s", attempt, self.max_retries, source_file)

            await self.event_bus.emit(Event(
                type=EventType.HEAL_ATTEMPT, source="heal_engine",
                data={"file": source_file, "attempt": attempt},
            ))

            # 读取当前代码
            current_code = Path(source_file).read_text(encoding="utf-8", errors="replace")

            # 让执行者修复
            fix_result = await executor_agent.execute({
                "action": "fix_code",
                "file": source_file,
                "code": current_code,
                "error_output": test_result["stderr"][-2000:],  # 截取最后2000字符
                "test_file": test_file,
            })

            # 重新运行测试
            test_result = await self.run_tests(test_file, cwd=cwd)

            if test_result["passed"]:
                await self.event_bus.emit(Event(
                    type=EventType.HEAL_SUCCESS, source="heal_engine",
                    data={"file": source_file, "attempt": attempt},
                ))
                return {
                    "healed": 1, "attempts": attempt, "final_passed": True,
                    "message": f"自愈成功（第{attempt}次尝试）",
                }

        # 达到最大重试次数
        await self.event_bus.emit(Event(
            type=EventType.HEAL_FAILED, source="heal_engine",
            data={"file": source_file, "attempts": self.max_retries},
        ))
        return {
            "healed": 0, "attempts": self.max_retries, "final_passed": False,
            "message": f"自愈失败（{self.max_retries}次重试后仍不通过）",
            "last_error": test_result["stderr"][:1000],
        }

    def _parse_pytest_output(self, output: str) -> dict[str, Any]:
        """解析pytest输出提取统计."""
        stats: dict[str, Any] = {"passed": 0, "failed": 0, "errors": 0, "warnings": 0}

        for line in output.split("\n"):
            # 匹配 "X passed, Y failed" 格式
            if "passed" in line or "failed" in line:
                import re
                if m := re.search(r"(\d+) passed", line):
                    stats["passed"] = int(m.group(1))
                if m := re.search(r"(\d+) failed", line):
                    stats["failed"] = int(m.group(1))
                if m := re.search(r"(\d+) error", line):
                    stats["errors"] = int(m.group(1))
                if m := re.search(r"(\d+) warning", line):
                    stats["warnings"] = int(m.group(1))

        return stats

    async def get_coverage(self, cwd: str = ".") -> dict[str, Any]:
        """获取测试覆盖率."""
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "pytest", "--cov", "--cov-report=json", "--cov-report=term-missing",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=180)

            # 读取coverage.json
            coverage_path = Path(cwd) / "coverage.json"
            if coverage_path.exists():
                import json
                data = json.loads(coverage_path.read_text())
                total_pct = data.get("totals", {}).get("percent_covered", 0)
                return {
                    "total_coverage": round(total_pct, 1),
                    "files": len(data.get("files", {})),
                    "meets_threshold": total_pct >= 80,
                }
        except Exception as e:
            logger.warning("覆盖率获取失败: %s", e)

        return {"total_coverage": 0, "files": 0, "meets_threshold": False}
