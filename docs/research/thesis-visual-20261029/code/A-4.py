    def remaining_seconds(self) -> float:
        return max(0.0, self.timeout_seconds - (self.clock() - self._started_at))

    def check_time(self):
        if self.remaining_seconds <= 0:
            raise RuntimeLimit("RUN_DEADLINE", "本轮时间预算已用完，未继续启动模型或工具。")

    def before_model(self):
        self.check_time()
        if self.model_calls >= self.max_model_calls:
            raise RuntimeLimit("MODEL_CALL_BUDGET", "本轮模型调用预算已用完。")
        self.model_calls += 1

    def before_tool(self):
        self.check_time()
        if self.tool_calls >= self.max_tool_calls:
            raise RuntimeLimit("TOOL_CALL_BUDGET", "本轮工具调用次数已达上限，该工具未启动。")
        self.tool_calls += 1
