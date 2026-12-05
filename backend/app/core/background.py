"""网关后台任务：有界日志队列与按天用量聚合调度。

请求日志异步写入，不进入响应关键路径；队列满时丢弃并计数。
按天聚合固定在 UTC 00:10 触发，具体聚合逻辑由服务层注册。
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any

from loguru import logger

DEFAULT_LOG_QUEUE_LIMIT = 10_000
AGGREGATE_HOUR_UTC = 0
AGGREGATE_MINUTE_UTC = 10


class AsyncLogQueue:
    """有界异步队列 + 单消费者工作协程。

    `put_nowait` 永不阻塞；队列满时返回 False 并累加 `dropped`。
    写入失败只记录应用日志，不向调用方抛出。
    """

    def __init__(self, maxsize: int = DEFAULT_LOG_QUEUE_LIMIT) -> None:
        self._queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=maxsize)
        self._handler: Callable[[Any], Awaitable[None]] | None = None
        self._worker: asyncio.Task[None] | None = None
        self._stopping = False
        self.enqueued = 0
        self.dropped = 0
        self.failed = 0

    @property
    def running(self) -> bool:
        return self._worker is not None and not self._worker.done()

    @property
    def size(self) -> int:
        return self._queue.qsize()

    def set_handler(self, handler: Callable[[Any], Awaitable[None]]) -> None:
        self._handler = handler

    async def start(self) -> None:
        if self.running:
            return
        self._stopping = False
        self._worker = asyncio.create_task(self._run(), name="gateway-log-queue")

    def put_nowait(self, item: Any) -> bool:
        if self._stopping:
            return False
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            self.dropped += 1
            logger.warning("网关日志队列已满，丢弃一条日志（已丢弃 {} 条）", self.dropped)
            return False
        self.enqueued += 1
        return True

    async def _run(self) -> None:
        while True:
            item = await self._queue.get()
            try:
                if self._handler is not None:
                    await self._handler(item)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.failed += 1
                logger.exception("网关请求日志写入失败")
            finally:
                self._queue.task_done()

    async def stop(self, drain_timeout: float = 5.0) -> None:
        """停止接收新日志，尽量排空队列后取消工作协程。"""
        self._stopping = True
        worker = self._worker
        if worker is None:
            return
        if not self._queue.empty():
            try:
                await asyncio.wait_for(self._queue.join(), timeout=drain_timeout)
            except TimeoutError:
                logger.warning("网关日志队列排空超时，仍有 {} 条未写入", self._queue.qsize())
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
        self._worker = None


class DailyAggregationScheduler:
    """按 UTC 日期每天固定时刻触发的调度器。"""

    def __init__(
        self,
        handler: Callable[[], Awaitable[None]] | None = None,
        *,
        hour: int = AGGREGATE_HOUR_UTC,
        minute: int = AGGREGATE_MINUTE_UTC,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._handler = handler
        self.hour = hour
        self.minute = minute
        self._clock = clock or (lambda: datetime.now(UTC))
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def set_handler(self, handler: Callable[[], Awaitable[None]]) -> None:
        self._handler = handler

    def next_run_at(self) -> datetime:
        now = self._clock()
        target = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return target

    async def start(self) -> None:
        if self.running:
            return
        self._task = asyncio.create_task(self._run(), name="gateway-daily-aggregation")

    async def _run(self) -> None:
        while True:
            delay = max(0.0, (self.next_run_at() - self._clock()).total_seconds())
            await asyncio.sleep(delay)
            try:
                if self._handler is not None:
                    await self._handler()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("网关按天用量聚合任务失败")

    async def stop(self) -> None:
        task = self._task
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        self._task = None


class GatewayBackground:
    """网关后台任务集合：日志队列 + 按天聚合，供 lifespan 启停。"""

    def __init__(self, queue_limit: int = DEFAULT_LOG_QUEUE_LIMIT) -> None:
        self.log_queue = AsyncLogQueue(queue_limit)
        self.aggregation = DailyAggregationScheduler()

    def register_log_handler(self, handler: Callable[[Any], Awaitable[None]]) -> None:
        self.log_queue.set_handler(handler)

    def register_aggregation_handler(self, handler: Callable[[], Awaitable[None]]) -> None:
        self.aggregation.set_handler(handler)

    async def start(self) -> None:
        await self.log_queue.start()
        await self.aggregation.start()

    async def stop(self) -> None:
        await self.aggregation.stop()
        await self.log_queue.stop()


gateway_background = GatewayBackground()
