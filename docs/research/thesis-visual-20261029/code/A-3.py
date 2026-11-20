    def execute(self, call: Callable[[], Any], timeout_seconds: float = 30.0):
        timeout_seconds = float(timeout_seconds)
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise RuntimeLimit("RUN_DEADLINE", "本轮时间预算已用完，工具未启动。")
        if not self._slots.acquire(blocking=False):
            raise RuntimeLimit("TOOL_CAPACITY", "工具执行繁忙，请稍后重试；本次工具未启动。")
        try:
            context = contextvars.copy_context()
            future = self._pool.submit(context.run, call)
        except BaseException:
            self._slots.release()
            raise
        future.add_done_callback(lambda _future: self._slots.release())
        try:
            return future.result(timeout=timeout_seconds)
        except FutureTimeout as exc:
            # Never release this slot here, cancel/retry the call, or wait for
            # executor shutdown: the operation may still be in flight.
            raise RuntimeLimit(
                "TOOL_TIMEOUT", "工具等待超时，已启动的操作可能仍在运行，请勿立即重复提交。",
                may_still_run=True,
            ) from exc
