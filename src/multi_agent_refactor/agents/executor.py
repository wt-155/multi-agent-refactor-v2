"""执行者Agent - DeepSeek生成代码 + Git集成写入."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

from multi_agent_refactor.core.agent_base import BaseAgent
from multi_agent_refactor.core.event_bus import Event, EventBus, EventType
from multi_agent_refactor.core.model_client import ModelClient

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是一个高级软件工程师，擅长编写和修复代码。
只返回代码，不要解释。确保代码语法正确、可直接运行。"""

TEST_SYSTEM_PROMPT = """你是一个资深测试工程师，擅长编写高覆盖率的单元测试。
使用pytest框架，包含正常路径、边界条件和异常处理测试。"""


class ExecutorAgent(BaseAgent):
    """执行者Agent（DeepSeek+Aider）- 生成海量代码/单测，Diff写入，自动Git提交."""

    def __init__(self, model_client: ModelClient, event_bus: EventBus) -> None:
        super().__init__(name="executor", model_client=model_client, event_bus=event_bus)

    async def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        """执行代码写入任务."""
        action = task.get("action", "write")
        results: dict[str, Any] = {"action": action, "files_written": [], "tests_generated": []}

        if action == "generate_tests":
            results = await self._generate_tests(task)
        elif action == "apply_refactor":
            results = await self._apply_refactor(task)
        elif action == "write_code":
            results = await self._write_code(task)
        elif action == "fix_code":
            results = await self._fix_code(task)

        self._task_count += 1
        return results

    async def _generate_tests(self, task: dict[str, Any]) -> dict[str, Any]:
        """为目标文件生成pytest测试用例."""
        target_file = task.get("target_file", "")
        source_code = task.get("source_code", "")
        context = task.get("context", "")

        prompt = f"""为以下Python代码生成完整的pytest单元测试：

文件: {target_file}
源代码:
```python
{source_code}
```

上下文: {context}

要求：
1. 覆盖所有公开方法
2. 正常路径 + 边界条件 + 异常处理
3. 使用pytest fixtures
4. 覆盖率目标 >= 80%
5. 只返回测试代码"""

        test_code = await self.llm_chat(prompt, system=TEST_SYSTEM_PROMPT)

        # 写入测试文件
        test_path = self._get_test_path(target_file)
        Path(test_path).parent.mkdir(parents=True, exist_ok=True)
        Path(test_path).write_text(test_code, encoding="utf-8")

        await self.event_bus.emit(Event(
            type=EventType.TEST_GENERATED, source=self.name,
            data={"file": target_file, "test_file": test_path},
        ))

        return {"tests_generated": [{"source": target_file, "test_file": test_path, "code": test_code}]}

    async def _apply_refactor(self, task: dict[str, Any]) -> dict[str, Any]:
        """应用重构修改到文件."""
        file_path = task.get("file", "")
        original_code = task.get("original_code", "")
        refactor_instructions = task.get("instructions", "")

        prompt = f"""根据以下重构指令修改代码：

原始代码:
```python
{original_code}
```

重构指令: {refactor_instructions}

返回重构后的完整代码："""

        new_code = await self.llm_chat(prompt, system=SYSTEM_PROMPT)

        # 提取纯代码（去除markdown标记）
        new_code = self._extract_code(new_code)

        # 备份原文件
        if Path(file_path).exists():
            backup_path = file_path + ".bak"
            Path(backup_path).write_text(original_code, encoding="utf-8")

        # 写入新代码
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        Path(file_path).write_text(new_code, encoding="utf-8")

        await self.event_bus.emit(Event(
            type=EventType.REFACTOR_FILE_WRITTEN, source=self.name,
            data={"file": file_path},
        ))

        return {"files_written": [{"file": file_path, "original_size": len(original_code), "new_size": len(new_code)}]}

    async def _write_code(self, task: dict[str, Any]) -> dict[str, Any]:
        """生成并写入新代码文件."""
        file_path = task.get("file", "")
        description = task.get("description", "")
        language = task.get("language", "python")

        prompt = f"""实现以下{language}模块：

文件: {file_path}
需求: {description}

返回完整的实现代码："""

        code = await self.llm_chat(prompt, system=SYSTEM_PROMPT)
        code = self._extract_code(code)

        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        Path(file_path).write_text(code, encoding="utf-8")

        return {"files_written": [{"file": file_path, "size": len(code)}]}

    async def _fix_code(self, task: dict[str, Any]) -> dict[str, Any]:
        """修复代码错误（自愈核心）."""
        file_path = task.get("file", "")
        current_code = task.get("code", "")
        error_output = task.get("error_output", "")
        test_file = task.get("test_file", "")

        prompt = f"""以下Python代码在运行测试时出错，请修复：

文件: {file_path}
当前代码:
```python
{current_code}
```

测试错误输出:
```
{error_output}
```

要求：分析错误根因，修复代码。只返回修复后的完整代码。"""

        fixed_code = await self.llm_chat(prompt, system=SYSTEM_PROMPT)
        fixed_code = self._extract_code(fixed_code)

        # 写入修复后的代码
        Path(file_path).write_text(fixed_code, encoding="utf-8")

        return {"files_written": [{"file": file_path, "fix": True, "size": len(fixed_code)}]}

    def _get_test_path(self, source_path: str) -> str:
        """根据源文件路径生成测试文件路径."""
        p = Path(source_path)
        parts = list(p.parts)
        if "src" in parts:
            idx = parts.index("src")
            parts[idx] = "tests"
        else:
            parts.insert(0, "tests")
        test_name = f"test_{p.name}"
        parts[-1] = test_name
        return str(Path(*parts))

    def _extract_code(self, text: str) -> str:
        """从LLM响应中提取纯代码."""
        text = text.strip()
        if "```" in text:
            lines = text.split("\n")
            code_lines = []
            in_block = False
            for line in lines:
                if line.strip().startswith("```") and not in_block:
                    in_block = True
                    continue
                elif line.strip().startswith("```") and in_block:
                    in_block = False
                    continue
                elif in_block:
                    code_lines.append(line)
            return "\n".join(code_lines) if code_lines else text
        return text
