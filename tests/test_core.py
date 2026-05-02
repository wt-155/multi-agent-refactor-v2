"""协调器、调度器、协议、模型客户端综合测试."""

import pytest
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from multi_agent_refactor.core.protocol import (
    AgentMessage, MessageType, MessagePriority, RefactorTask,
    AnalysisReport, ScanResult, HealResult, AuditReview,
)
from multi_agent_refactor.core.event_bus import EventBus, Event, EventType
from multi_agent_refactor.core.scheduler import DAGScheduler, TaskNode, PipelineBuilder
from multi_agent_refactor.core.model_client import DemoModelClient
from multi_agent_refactor.config import SystemConfig, ModelConfig


# ── Protocol Tests ──

class TestAgentMessage:

    def test_create_message(self):
        msg = AgentMessage(sender="analyst", receiver="architect", msg_type=MessageType.REQUEST, action="scan")
        assert msg.sender == "analyst"
        assert msg.receiver == "architect"
        assert msg.msg_type == MessageType.REQUEST
        assert len(msg.id) == 16

    def test_reply(self):
        msg = AgentMessage(sender="analyst", receiver="architect", msg_type=MessageType.REQUEST, action="scan")
        reply = msg.reply("architect", "scan_done", {"files": 10})
        assert reply.sender == "architect"
        assert reply.receiver == "analyst"
        assert reply.correlation_id == msg.id
        assert reply.payload == {"files": 10}

    def test_error_reply(self):
        msg = AgentMessage(sender="analyst", receiver="executor", msg_type=MessageType.REQUEST, action="write")
        err = msg.error_reply("executor", "File not found", "path/to/file")
        assert err.msg_type == MessageType.ERROR
        assert err.payload["error"] == "File not found"

    def test_to_dict(self):
        msg = AgentMessage(sender="a", receiver="b", msg_type=MessageType.BROADCAST, action="test")
        d = msg.to_dict()
        assert d["sender"] == "a"
        assert d["type"] == "broadcast"

    def test_expired(self):
        from datetime import datetime, timedelta
        msg = AgentMessage(sender="a", receiver="b", msg_type=MessageType.REQUEST, action="x", ttl=0)
        # 手动将timestamp设为过去时间以确保过期
        msg.timestamp = datetime.now() - timedelta(seconds=1)
        assert msg.is_expired is True

    def test_not_expired(self):
        msg = AgentMessage(sender="a", receiver="b", msg_type=MessageType.REQUEST, action="x", ttl=300)
        assert msg.is_expired is False


class TestRefactorTask:

    def test_create_task(self):
        task = RefactorTask(title="Refactor module A", task_type="refactor", target_files=["a.py"])
        assert task.title == "Refactor module A"
        assert task.status == "pending"
        assert task.id.startswith("task-")

    def test_default_dependencies(self):
        task = RefactorTask()
        assert task.dependencies == []
        assert task.retries == 0


class TestAnalysisReport:

    def test_create_report(self):
        report = AnalysisReport(title="Test", priority="high", estimated_complexity="medium")
        assert report.title == "Test"
        assert report.technical_components == []


class TestDataClasses:

    def test_scan_result(self):
        sr = ScanResult(total_files=5, languages={"python": 3, "javascript": 2})
        assert sr.total_files == 5
        assert sr.languages["python"] == 3

    def test_heal_result(self):
        hr = HealResult(total_issues=10, healed=8, failed=2)
        assert hr.healed == 8
        assert hr.final_test_pass_rate == 0.0  # default

    def test_audit_review(self):
        ar = AuditReview(description="test", status="pending")
        assert ar.id  # has auto-generated ID
        assert ar.status == "pending"


# ── DemoModelClient Tests ──

class TestDemoModelClient:

    @pytest.mark.asyncio
    async def test_analysis_response(self):
        client = DemoModelClient()
        result = await client.chat([{"role": "user", "content": "分析这个需求"}])
        parsed = json.loads(result)
        assert "title" in parsed
        assert "acceptance_criteria" in parsed

    @pytest.mark.asyncio
    async def test_test_generation_response(self):
        client = DemoModelClient()
        result = await client.chat([{"role": "user", "content": "生成测试代码"}])
        assert "test_" in result or "pytest" in result or "def test" in result

    @pytest.mark.asyncio
    async def test_refactor_response(self):
        client = DemoModelClient()
        result = await client.chat([{"role": "user", "content": "生成重构方案"}])
        parsed = json.loads(result)
        assert "phases" in parsed

    @pytest.mark.asyncio
    async def test_fix_response(self):
        client = DemoModelClient()
        result = await client.chat([{"role": "user", "content": "修复这个错误"}])
        assert "class" in result or "def" in result

    @pytest.mark.asyncio
    async def test_stats(self):
        client = DemoModelClient()
        await client.chat([{"role": "user", "content": "测试"}])
        assert client.stats["calls"] == 1

    @pytest.mark.asyncio
    async def test_fallback_response(self):
        client = DemoModelClient()
        result = await client.chat([{"role": "user", "content": "unrecognized"}])
        assert result  # should have some response


# ── DAGScheduler Tests ──

class TestDAGScheduler:

    @pytest.mark.asyncio
    async def test_single_task_execution(self):
        scheduler = DAGScheduler(max_concurrency=2)
        results = []

        async def executor(params):
            results.append(params)
            return "done"

        scheduler.register_executor("worker", executor)
        scheduler.add_task(TaskNode(id="t1", agent_name="worker", action="do"))

        report = await scheduler.run()
        assert report["completed"] == 1
        assert report["success"] is True
        assert len(results) == 1

    @pytest.mark.asyncio
    async def test_parallel_execution(self):
        scheduler = DAGScheduler(max_concurrency=4)
        execution_order = []

        async def executor(params):
            execution_order.append(params.get("_task_id", "unknown"))
            await asyncio.sleep(0.01)
            return "done"

        scheduler.register_executor("worker", executor)
        scheduler.add_task(TaskNode(id="a", agent_name="worker", action="do"))
        scheduler.add_task(TaskNode(id="b", agent_name="worker", action="do"))
        scheduler.add_task(TaskNode(id="c", agent_name="worker", action="do"))

        report = await scheduler.run()
        assert report["completed"] == 3

    @pytest.mark.asyncio
    async def test_dependency_chain(self):
        scheduler = DAGScheduler(max_concurrency=2)
        results = {}

        async def executor(params):
            deps = params.get("_dependency_results", {})
            task_id = None
            for t in scheduler._tasks.values():
                if t.status == "running":
                    task_id = t.id
            if task_id:
                results[task_id] = deps
            return f"done-{task_id}"

        scheduler.register_executor("worker", executor)
        scheduler.add_task(TaskNode(id="step1", agent_name="worker", action="do"))
        scheduler.add_task(TaskNode(id="step2", agent_name="worker", action="do", dependencies=["step1"]))
        scheduler.add_task(TaskNode(id="step3", agent_name="worker", action="do", dependencies=["step2"]))

        report = await scheduler.run()
        assert report["completed"] == 3
        # step3 should depend on step2 which depends on step1
        assert report["success"] is True

    @pytest.mark.asyncio
    async def test_failed_task(self):
        scheduler = DAGScheduler(max_concurrency=1)

        async def failing_executor(params):
            raise RuntimeError("intentional failure")

        scheduler.register_executor("worker", failing_executor)
        scheduler.add_task(TaskNode(id="t1", agent_name="worker", action="do", max_retries=1))

        report = await scheduler.run()
        assert report["failed"] == 1
        assert report["success"] is False

    @pytest.mark.asyncio
    async def test_no_executor_registered(self):
        scheduler = DAGScheduler()
        scheduler.add_task(TaskNode(id="t1", agent_name="nonexistent", action="do"))

        report = await scheduler.run()
        assert report["failed"] == 1


class TestPipelineBuilder:

    def test_add_sequential(self):
        scheduler = DAGScheduler()
        builder = PipelineBuilder(scheduler)
        ids = builder.sequential([
            ("analyst", "analyze", {"req": "test"}),
            ("architect", "scan", None),
            ("executor", "execute", None),
        ])
        assert len(ids) == 3
        assert len(scheduler._tasks) == 3

        # Verify chain dependencies
        assert scheduler._tasks[ids[1]].dependencies == [ids[0]]
        assert scheduler._tasks[ids[2]].dependencies == [ids[1]]

    def test_add_parallel(self):
        scheduler = DAGScheduler()
        builder = PipelineBuilder(scheduler)
        ids = builder.parallel([
            ("worker1", "do", None),
            ("worker2", "do", None),
            ("worker3", "do", None),
        ])
        assert len(ids) == 3
        # All should have no dependencies
        for tid in ids:
            assert scheduler._tasks[tid].dependencies == []


# ── Config Tests ──

class TestConfig:

    def test_default_config(self):
        config = SystemConfig()
        assert config.agents.analyst.provider == "zhipu"
        assert config.agents.architect.provider == "anthropic"
        assert config.agents.executor.provider == "deepseek"
        assert config.testing.framework == "pytest"
        assert config.testing.coverage_threshold == 80
        assert config.testing.max_heal_retries == 3
        assert config.web.port == 8765
        assert config.log_level == "INFO"

    def test_model_config(self):
        cfg = ModelConfig(provider="openai", model="gpt-4o", api_key="test-key")
        assert cfg.provider == "openai"
        assert cfg.max_tokens == 4096
        assert cfg.temperature == 0.1

    def test_load_config_from_env(self, monkeypatch):
        monkeypatch.setenv("CLAUDE_API_KEY", "test-claude-key")
        monkeypatch.setenv("DEEPSEEK_API_KEY", "test-ds-key")
        monkeypatch.setenv("MAR_LOG_LEVEL", "DEBUG")

        from multi_agent_refactor.config import load_config
        config = load_config()
        assert config.agents.architect.api_key == "test-claude-key"
        assert config.agents.executor.api_key == "test-ds-key"
        assert config.log_level == "DEBUG"


# ── Performance Tracker Tests ──

class TestPerformanceTracker:

    def test_pipeline_lifecycle(self):
        from multi_agent_refactor.utils.perf_tracker import PerformanceTracker

        tracker = PerformanceTracker()
        perf = tracker.start_pipeline("test-001")
        assert perf.pipeline_id == "test-001"
        assert perf.total_cost == 0
        assert perf.total_tokens == 0

        tracker.update_agent_stats("analyst", "glm-4-plus", {
            "calls": 2, "tokens_in": 1000, "tokens_out": 500, "total_cost_ms": 2000,
        })
        tracker.record_phase("analysis", 1.5)
        tracker.end_pipeline()

        summary = tracker.get_summary()
        assert summary["total_pipelines"] == 1
        assert summary["total_cost_usd"] > 0

    def test_cost_savings_calculation(self):
        from multi_agent_refactor.utils.perf_tracker import PerformanceTracker

        tracker = PerformanceTracker()
        perf = tracker.start_pipeline("test-002")

        # DeepSeek is much cheaper than Claude
        tracker.update_agent_stats("executor", "deepseek-chat", {
            "calls": 10, "tokens_in": 50000, "tokens_out": 20000, "total_cost_ms": 10000,
        })
        tracker.update_agent_stats("architect", "claude-sonnet-4-20250514", {
            "calls": 3, "tokens_in": 10000, "tokens_out": 5000, "total_cost_ms": 5000,
        })
        tracker.end_pipeline()

        summary = tracker.get_summary()
        # Should show savings from routing to DeepSeek
        assert summary["cost_savings_pct"] > 0
