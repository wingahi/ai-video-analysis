from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from starlette.requests import Request
from starlette.responses import Response

TASKS_TOTAL = Counter("aiva_tasks_total", "Tasks by status", ["status"])
TASK_STAGE_SECONDS = Histogram(
    "aiva_task_stage_seconds", "Stage duration seconds", ["stage"], buckets=(1, 5, 15, 30, 60, 120, 300, 600)
)
QUEUE_DEPTH = Gauge("aiva_queue_depth", "Queue depth", ["queue"])
RAG_REQUESTS = Counter("aiva_rag_requests_total", "RAG requests", ["outcome"])
RAG_LATENCY = Histogram(
    "aiva_rag_latency_seconds", "RAG latency seconds", buckets=(0.5, 1, 2, 4, 8, 15, 30, 60)
)
CAPABILITY_READY = Gauge("aiva_capability_ready", "Required capabilities available")
TASK_FAILURES = Counter("aiva_task_failures_total", "Task failures by error code", ["code"])
ESTIMATED_COST = Counter("aiva_estimated_cost_total", "Estimated cost", ["tenant_id"])
HTTP_REQUESTS = Counter(
    "aiva_http_requests_total", "HTTP requests", ["method", "path", "status"]
)


async def metrics_app(request: Request) -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
