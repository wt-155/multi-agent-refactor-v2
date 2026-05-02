"""Agent基类 - 所有Agent的抽象基类."""

from __future__ import annotations

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from typing import Any

from multi_agent_refactor.core.event_bus import Event, EventBus, EventType
from multi_agent_refactor.core.protocol import AgentMessage
from multi_agent_refactor.core.model_client import ModelClient

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Agent抽象基类，定义统一的生命周期和通信接口."""

    def __init__(self, name: str, model_client: ModelClient, event_bus: EventBus) -> None:
        self.name = name
        self.model_client = model_client
        self.event_bus = event_bus
        self._running = False
        self._task_count = 0
        self._error_count = 0
        self._start_time: float = 0
        self._inbox: asyncio.Queue[AgentMessage] = asyncio.Queue(maxsize=100)
        self._processor_task: asyncio.Task[None] | None = None

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def stats(self) -> dict[str, Any]:
        uptime = time.time() - self._start_time if self._start_time else 0
        return {
            "name": self.name,
            "running": self._running,
            "uptime_seconds": round(uptime, 1),
            "tasks_completed": self._task_count,
            "errors": self._error_count,
            "inbox_size": self._inbox.qsize(),
            "model_stats": self.model_client.stats,
        }

    async def start(self) -> None:
        """启动Agent."""
        self._running = True
        self._start_time = time.time()
        self._processor_task = asyncio.create_task(self._message_loop())
        await self.event_bus.emit(Event(
            type=EventType.AGENT_HEARTBEAT,
            source=self.name,
            data={"status": "started"},
        ))
        logger.info("Agent [%s] 已启动", self.name)

    async def stop(self) -> None:
        """停止Agent."""
        self._running = False
        if self._processor_task:
            self._processor_task.cancel()
            try:
                await self._processor_task
            except asyncio.CancelledError:
                pass
        logger.info("Agent [%s] 已停止 (完成任务: %d, 错误: %d)", self.name, self._task_count, self._error_count)

    async def send_message(self, msg: AgentMessage) -> None:
        """发送消息到其他Agent（通过事件总线中转）."""
        await self.event_bus.emit(Event(
            type=EventType.AGENT_MESSAGE,
            source=self.name,
            data=msg.to_dict(),
        ))

    async def receive_message(self, msg: AgentMessage) -> None:
        """接收消息，放入队列."""
        if not msg.is_expired:
            await self._inbox.put(msg)

    async def _message_loop(self) -> None:
        """消息处理循环."""
        while self._running:
            try:
                msg = await asyncio.wait_for(self._inbox.get(), timeout=1.0)
                await self._handle_message(msg)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("[%s] 消息处理异常: %s", self.name, e)
                self._error_count += 1

    async def _handle_message(self, msg: AgentMessage) -> None:
        """处理接收到的消息 - 子类可覆盖."""
        logger.debug("[%s] 收到消息: %s -> %s", self.name, msg.sender, msg.action)

    async def llm_chat(
        self,
        prompt: str,
        system: str = "",
        json_mode: bool = False,
    ) -> str:
        """调用LLM的便捷方法."""
        return await self.model_client.chat(
            messages=[{"role": "user", "content": prompt}],
            system=system,
            json_mode=json_mode,
        )

    async def llm_json(self, prompt: str, system: str = "") -> dict[str, Any]:
        """调用LLM并解析JSON响应."""
        import json
        raw = await self.llm_chat(prompt, system=system, json_mode=True)
        # 提取JSON（兼容markdown代码块）
        text = raw.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])
        return json.loads(text)

    @abstractmethod
    async def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        """执行Agent的核心任务 - 子类必须实现."""
        ...
