import asyncio

import pytest

from backend.app.llm.queue import (
    InferenceDuplicateUserError,
    InferenceQueue,
    InferenceQueueFullError,
    InferenceQueueTimeoutError,
)


@pytest.mark.asyncio
async def test_single_active_and_fifo_ordering() -> None:
    queue = InferenceQueue(max_active=1, max_waiting=3, max_per_user=1, wait_timeout_seconds=5.0)
    order: list[str] = []
    first_entered = asyncio.Event()
    release_first = asyncio.Event()

    async def worker(user_id: str, wait_event: asyncio.Event | None = None) -> None:
        async with queue.slot(user_id):
            order.append(user_id)
            if wait_event is not None:
                first_entered.set()
                await wait_event.wait()

    t1 = asyncio.create_task(worker("u1", release_first))
    await first_entered.wait()
    assert queue.active_count == 1

    t2 = asyncio.create_task(worker("u2"))
    await asyncio.sleep(0)
    t3 = asyncio.create_task(worker("u3"))
    await asyncio.sleep(0)
    assert queue.waiting_count == 2

    release_first.set()
    await asyncio.gather(t1, t2, t3)
    assert order == ["u1", "u2", "u3"]
    assert queue.active_count == 0
    assert queue.waiting_count == 0


@pytest.mark.asyncio
async def test_queue_full_and_duplicate_user_rejection() -> None:
    queue = InferenceQueue(max_active=1, max_waiting=3, max_per_user=1, wait_timeout_seconds=5.0)
    first_entered = asyncio.Event()
    release_first = asyncio.Event()

    async def hold(user_id: str) -> None:
        async with queue.slot(user_id):
            first_entered.set()
            await release_first.wait()

    t1 = asyncio.create_task(hold("u1"))
    await first_entered.wait()

    # Same user rejected while active
    with pytest.raises(InferenceDuplicateUserError):
        await queue.acquire("u1")

    # Fill 3 waiting slots
    waiters = [asyncio.create_task(queue.acquire(f"u{i}")) for i in (2, 3, 4)]
    await asyncio.sleep(0)
    assert queue.waiting_count == 3

    # Same user rejected while queued
    with pytest.raises(InferenceDuplicateUserError):
        await queue.acquire("u2")

    # 4th waiting user rejected with queue full
    with pytest.raises(InferenceQueueFullError):
        await queue.acquire("u5")

    release_first.set()
    await t1
    for i, w in enumerate(waiters, start=2):
        await w
        await queue.release(f"u{i}")

    assert queue.active_count == 0
    assert queue.waiting_count == 0
    assert queue.user_count("u1") == 0


@pytest.mark.asyncio
async def test_wait_timeout_cancellation_and_exception_cleanup() -> None:
    queue = InferenceQueue(max_active=1, max_waiting=3, max_per_user=1, wait_timeout_seconds=0.05)
    first_entered = asyncio.Event()
    release_first = asyncio.Event()

    async def hold() -> None:
        async with queue.slot("u1"):
            first_entered.set()
            await release_first.wait()

    t1 = asyncio.create_task(hold())
    await first_entered.wait()

    # Wait timeout
    with pytest.raises(InferenceQueueTimeoutError):
        await queue.acquire("u2")
    assert queue.waiting_count == 0
    assert queue.user_count("u2") == 0

    # Cancel while waiting
    t_wait = asyncio.create_task(queue.acquire("u3"))
    await asyncio.sleep(0)
    assert queue.waiting_count == 1
    t_wait.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t_wait
    assert queue.waiting_count == 0
    assert queue.user_count("u3") == 0

    release_first.set()
    await t1

    # Exception during active generation releases slot
    with pytest.raises(RuntimeError):
        async with queue.slot("u4"):
            raise RuntimeError("boom")

    assert queue.active_count == 0
    assert queue.user_count("u4") == 0

    # Subsequent request succeeds
    async with queue.slot("u4"):
        assert queue.active_count == 1
    assert queue.active_count == 0


@pytest.mark.asyncio
async def test_active_generation_cancellation_and_middle_waiter_fifo() -> None:
    queue = InferenceQueue(max_active=1, max_waiting=3, max_per_user=1, wait_timeout_seconds=5.0)
    entered = asyncio.Event()

    async def active_task() -> None:
        async with queue.slot("u1"):
            entered.set()
            await asyncio.Future()

    t1 = asyncio.create_task(active_task())
    await entered.wait()
    t1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t1
    assert queue.active_count == 0
    assert queue.user_count("u1") == 0

    # Middle-waiter cancellation preserves FIFO for remaining waiters
    order: list[str] = []
    hold_entered = asyncio.Event()
    release_hold = asyncio.Event()

    async def hold() -> None:
        async with queue.slot("u0"):
            hold_entered.set()
            await release_hold.wait()

    async def waiter(uid: str) -> None:
        async with queue.slot(uid):
            order.append(uid)

    t_hold = asyncio.create_task(hold())
    await hold_entered.wait()
    w1 = asyncio.create_task(waiter("w1"))
    await asyncio.sleep(0)
    w2 = asyncio.create_task(waiter("w2"))
    await asyncio.sleep(0)
    w3 = asyncio.create_task(waiter("w3"))
    await asyncio.sleep(0)

    w2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await w2

    release_hold.set()
    await asyncio.gather(t_hold, w1, w3)
    assert order == ["w1", "w3"]
    assert queue.active_count == 0
    assert queue.waiting_count == 0


@pytest.mark.asyncio
async def test_slot_streaming_response_unstarted_cleanup() -> None:
    pytest.importorskip("docx")
    from backend.app.api.routes.chat import _SlotStreamingResponse

    cleaned = 0

    async def on_cleanup() -> None:
        nonlocal cleaned
        cleaned += 1

    async def never_iterated():
        yield "data: hi\n\n"

    resp = _SlotStreamingResponse(never_iterated(), on_cleanup=on_cleanup)
    # Simulate ASGI call where send raises before body iteration completes
    async def failing_send(_msg) -> None:
        raise RuntimeError("client disconnected before body")

    async def dummy_receive():
        return {"type": "http.disconnect"}

    with pytest.raises(RuntimeError, match="client disconnected before body"):
        await resp({"type": "http", "method": "POST", "path": "/api/chat/stream", "headers": []}, dummy_receive, failing_send)
    assert cleaned == 1
