"""Metrics (Prometheus) and logging."""

from __future__ import annotations

import json
import logging
import sys
import time

from prometheus_client import Counter, Gauge, Histogram

LLM_REQUESTS = Counter("aistack_llm_requests_total", "LLM requests", ["provider", "model", "status"])
LLM_TOKENS = Counter("aistack_llm_tokens_total", "LLM tokens", ["provider", "model", "type"])
LLM_LATENCY = Histogram("aistack_llm_request_seconds", "LLM request latency", ["provider", "model"],
                        buckets=(0.5, 1, 2, 5, 10, 20, 40, 80, 160, 320))
TOOL_CALLS = Counter("aistack_tool_calls_total", "Tool calls", ["tool", "status"])
TASK_TRANSITIONS = Counter("aistack_task_transitions_total", "Task FSM transitions", ["to"])
AGENTS_ACTIVE = Gauge("aistack_agents_active", "Agent runs in progress", ["agent"])
HTTP_REQUESTS = Counter("aistack_http_requests_total", "HTTP requests", ["method", "route", "status"])
WS_CLIENTS = Gauge("aistack_ws_clients", "Connected WebSocket clients")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": round(time.time(), 3), "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        for k in ("tenant", "project", "agent", "task", "session"):
            if hasattr(record, k):
                out[k] = getattr(record, k)
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out)


def setup_logging(json_logs: bool = False, level: str = "INFO") -> None:
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(JsonFormatter() if json_logs else logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)
    for noisy in ("httpx", "httpcore", "aiosqlite", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
