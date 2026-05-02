"""事件总线 - Agent间通信的核心基础设施."""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Coroutine

logger = logging.getLogger(__name__)


class EventType(str, Enum):
    """系统事件类型."""
    # 生命周期
    SYSTEM_START = "system.start"
    SYSTEM_STOP = "system.stop"

    # 需求阶段
    REQUIREMENT_PARSED = "requirement.parsed"
    REQUIREMENT_VALIDATED = "requirement.validated"

    # 扫描阶段
    SCAN_STARTED = "scan.started"
    SCAN_FILE_FOUND = "scan.file_found"
    SCAN_DEPENDENCY_FOUND = "scan.dependency_found"
    SCAN_COMPLETED = "scan.completed"
    AST_ANALYSIS_DONE = "ast.analysis_done"
    CALL_GRAPH_BUILT = "call_graph.built"

    # 重构阶段
    REFACTOR_PLAN_GENERATED = "refactor.plan_generated"
    REFACTOR_STARTED = "refactor.started"
    REFACTOR_FILE_WRITTEN = "refactor.file_written"
    REFACTOR_COMPLETED = "refactor.completed"

    # 测试阶段
    TEST_GENERATED = "test.generated"
    TEST_STARTED = "test.started"
    TEST_PASSED = "test.passed"
    TEST_FAILED = "test.failed"

    # 自愈阶段
    HEAL_STARTED = "heal.started"
    HEAL_ATTEMPT = "heal.attempt"
    HEAL_SUCCESS = "heal.success"
    HEAL_FAILED = "heal.failed"

    # 审计阶段
    AUDIT_REVIEW_SUBMITTED = "audit.review_submitted"
    AUDIT_APPROVED = "audit.approved"
    AUDIT_REJECTED = "audit.rejected"

    # Git阶段
    GIT_COMMIT = "git.commit"
    GIT_BRANCH = "git.branch"

    # Agent间消息
    AGENT_MESSAGE = "agent.message"
    AGENT_ERROR = "agent.error"
    AGENT_HEARTBEAT = "agent.heartbeat"


@dataclass
class Event:
    """系统事件."""
    type: EventType
    source: str
    data: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    timestamp: datetime = field(default_factory=datetime.now)
    correlation_id: str = ""  # 关联ID，用于追踪同一任务链

    def __str__(self) -> str:
        return f"[{self.type.value}] from={self.source} id={self.id}"


# 事件处理器类型
EventHandler = Callable[[Event], Coroutine[Any, Any, None]]


class EventBus:
    """异步事件总线，支持发布/订阅模式."""

    def __init__(self) -> None:
        self._handlers: dict[EventType, list[EventHandler]] = {}
        self._global_handlers: list[EventHandler] = []
        self._history: list[Event] = []
        self._max_history = 1000
        self._lock = asyncio.Lock()

    def on(self, event_type: EventType, handler: EventHandler) -> None:
        """注册事件处理器."""
        if event_type not in self._handlers:
            self._handlers[event_type] = []
        self._handlers[event_type].append(handler)
        logger.debug("注册处理器: %s -> %s", event_type.value, handler.__qualname__)

    def on_all(self, handler: EventHandler) -> None:
        """注册全局事件处理器（审计员用）."""
        self._global_handlers.append(handler)

    def off(self, event_type: EventType, handler: EventHandler) -> None:
        """移除事件处理器."""
        if event_type in self._handlers:
            self._handlers[event_type] = [h for h in self._handlers[event_type] if h != handler]

    async def emit(self, event: Event) -> None:
        """发布事件，通知所有订阅者."""
        async with self._lock:
            self._history.append(event)
            if len(self._history) > self._max_history:
                self._history = self._history[-self._max_history:]

        logger.info("事件: %s", event)

        # 收集所有需要调用的处理器
        handlers = list(self._handlers.get(event.type, []))
        handlers.extend(self._global_handlers)

        if not handlers:
            return

        # 并发执行所有处理器
        tasks = []
        for handler in handlers:
            tasks.append(asyncio.create_task(self._safe_call(handler, event)))

        await asyncio.gather(*tasks, return_exceptions=True)

    async def _safe_call(self, handler: EventHandler, event: Event) -> None:
        """安全调用处理器，捕获异常避免阻塞总线."""
        try:
            await handler(event)
        except Exception as e:
            logger.error("事件处理器异常: %s -> %s: %s", event, handler.__qualname__, e)

    def get_history(self, event_type: EventType | None = None, limit: int = 50) -> list[Event]:
        """获取事件历史."""
        events = self._history
        if event_type:
            events = [e for e in events if e.type == event_type]
        return events[-limit:]

    def clear(self) -> None:
        """清空事件总线."""
        self._handlers.clear()
        self._global_handlers.clear()
        self._history.clear()
