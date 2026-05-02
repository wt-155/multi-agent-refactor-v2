"""Agent间消息协议 - 标准化的消息格式与路由."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class MessagePriority(int, Enum):
    LOW = 0
    NORMAL = 1
    HIGH = 2
    CRITICAL = 3


class MessageType(str, Enum):
    REQUEST = "request"
    RESPONSE = "response"
    BROADCAST = "broadcast"
    ERROR = "error"
    HEARTBEAT = "heartbeat"


@dataclass
class AgentMessage:
    """Agent间传递的标准消息."""
    sender: str
    receiver: str
    msg_type: MessageType
    action: str
    payload: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    correlation_id: str = ""
    priority: MessagePriority = MessagePriority.NORMAL
    timestamp: datetime = field(default_factory=datetime.now)
    ttl: int = 300  # 消息存活时间(秒)

    def reply(self, sender: str, action: str, payload: dict[str, Any] | None = None) -> AgentMessage:
        """创建回复消息."""
        return AgentMessage(
            sender=sender,
            receiver=self.sender,
            msg_type=MessageType.RESPONSE,
            action=action,
            payload=payload or {},
            correlation_id=self.id,
            priority=self.priority,
        )

    def error_reply(self, sender: str, error: str, details: str = "") -> AgentMessage:
        """创建错误回复."""
        return AgentMessage(
            sender=sender,
            receiver=self.sender,
            msg_type=MessageType.ERROR,
            action="error",
            payload={"error": error, "details": details},
            correlation_id=self.id,
        )

    @property
    def is_expired(self) -> bool:
        return (datetime.now() - self.timestamp).total_seconds() > self.ttl

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "sender": self.sender,
            "receiver": self.receiver,
            "type": self.msg_type.value,
            "action": self.action,
            "payload": self.payload,
            "correlation_id": self.correlation_id,
            "priority": self.priority.value,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class RefactorTask:
    """重构任务单元."""
    id: str = field(default_factory=lambda: f"task-{uuid.uuid4().hex[:8]}")
    title: str = ""
    description: str = ""
    task_type: str = "refactor"  # refactor | test | verify | heal
    target_files: list[str] = field(default_factory=list)
    priority: int = 5
    dependencies: list[str] = field(default_factory=list)
    status: str = "pending"  # pending | running | done | failed | healed
    result: dict[str, Any] = field(default_factory=dict)
    retries: int = 0
    max_retries: int = 3
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class AnalysisReport:
    """需求分析报告."""
    title: str = ""
    description: str = ""
    requirement_type: str = "feature"
    priority: str = "medium"
    acceptance_criteria: list[str] = field(default_factory=list)
    technical_components: list[dict[str, Any]] = field(default_factory=list)
    impact_analysis: dict[str, Any] = field(default_factory=dict)
    estimated_complexity: str = "medium"
    suggested_approach: str = ""


@dataclass
class RefactorPlan:
    """重构执行计划."""
    title: str = ""
    phases: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[RefactorTask] = field(default_factory=list)
    risks: list[dict[str, Any]] = field(default_factory=list)
    estimated_total_hours: float = 0


@dataclass
class ScanResult:
    """静态扫描结果."""
    total_files: int = 0
    languages: dict[str, int] = field(default_factory=dict)
    file_details: list[dict[str, Any]] = field(default_factory=list)
    dependency_graph: dict[str, list[str]] = field(default_factory=dict)
    code_smells: list[dict[str, Any]] = field(default_factory=list)
    complexity_hotspots: list[dict[str, Any]] = field(default_factory=list)
    refactoring_opportunities: list[dict[str, Any]] = field(default_factory=list)
    cyclomatic_complexity: dict[str, int] = field(default_factory=dict)


@dataclass
class HealResult:
    """自愈修复结果."""
    total_issues: int = 0
    healed: int = 0
    failed: int = 0
    skipped: int = 0
    details: list[dict[str, Any]] = field(default_factory=list)
    final_test_pass_rate: float = 0.0


@dataclass
class AuditReview:
    """审计审查记录."""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    review_type: str = "refactor"
    description: str = ""
    status: str = "pending"  # pending | approved | rejected
    priority: str = "medium"
    details: dict[str, Any] = field(default_factory=dict)
    reviewer: str = "auto"
    comments: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    reviewed_at: datetime | None = None
