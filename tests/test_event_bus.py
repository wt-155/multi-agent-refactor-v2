"""事件总线测试."""

import asyncio
import pytest
from multi_agent_refactor.core.event_bus import EventBus, Event, EventType


@pytest.fixture
def bus():
    return EventBus()


class TestEventBus:

    @pytest.mark.asyncio
    async def test_emit_calls_handler(self, bus):
        received = []

        async def handler(event: Event):
            received.append(event)

        bus.on(EventType.SCAN_STARTED, handler)
        await bus.emit(Event(type=EventType.SCAN_STARTED, source="test", data={"path": "."}))

        assert len(received) == 1
        assert received[0].source == "test"

    @pytest.mark.asyncio
    async def test_global_handler(self, bus):
        received = []

        async def handler(event: Event):
            received.append(event.type)

        bus.on_all(handler)
        await bus.emit(Event(type=EventType.SCAN_STARTED, source="test"))
        await bus.emit(Event(type=EventType.TEST_PASSED, source="test"))

        assert len(received) == 2
        assert EventType.SCAN_STARTED in received

    @pytest.mark.asyncio
    async def test_multiple_handlers(self, bus):
        count = [0]

        async def h1(e): count[0] += 1
        async def h2(e): count[0] += 1

        bus.on(EventType.SCAN_STARTED, h1)
        bus.on(EventType.SCAN_STARTED, h2)
        await bus.emit(Event(type=EventType.SCAN_STARTED, source="test"))

        assert count[0] == 2

    @pytest.mark.asyncio
    async def test_handler_error_does_not_break_bus(self, bus):
        async def bad_handler(e):
            raise RuntimeError("boom")

        good_received = [False]

        async def good_handler(e):
            good_received[0] = True

        bus.on(EventType.SCAN_STARTED, bad_handler)
        bus.on(EventType.SCAN_STARTED, good_handler)
        await bus.emit(Event(type=EventType.SCAN_STARTED, source="test"))

        assert good_received[0] is True

    @pytest.mark.asyncio
    async def test_off_removes_handler(self, bus):
        count = [0]

        async def handler(e):
            count[0] += 1

        bus.on(EventType.SCAN_STARTED, handler)
        await bus.emit(Event(type=EventType.SCAN_STARTED, source="test"))
        assert count[0] == 1

        bus.off(EventType.SCAN_STARTED, handler)
        await bus.emit(Event(type=EventType.SCAN_STARTED, source="test"))
        assert count[0] == 1  # 不变

    @pytest.mark.asyncio
    async def test_history(self, bus):
        async def noop(e): pass
        bus.on(EventType.SCAN_STARTED, noop)

        for i in range(5):
            await bus.emit(Event(type=EventType.SCAN_STARTED, source=f"test-{i}"))

        history = bus.get_history(EventType.SCAN_STARTED)
        assert len(history) == 5
        assert history[0].source == "test-0"

    @pytest.mark.asyncio
    async def test_history_limit(self, bus):
        async def noop(e): pass
        bus.on(EventType.SCAN_STARTED, noop)

        for i in range(10):
            await bus.emit(Event(type=EventType.SCAN_STARTED, source=f"test-{i}"))

        history = bus.get_history(limit=3)
        assert len(history) == 3

    @pytest.mark.asyncio
    async def test_clear(self, bus):
        async def noop(e): pass
        bus.on(EventType.SCAN_STARTED, noop)
        await bus.emit(Event(type=EventType.SCAN_STARTED, source="test"))

        bus.clear()
        assert bus.get_history() == []
