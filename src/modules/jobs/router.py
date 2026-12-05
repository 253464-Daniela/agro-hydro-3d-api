import asyncio
import json
from collections.abc import AsyncGenerator

from celery.result import AsyncResult
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from src.core.celery_app import celery_app
from src.modules.auth_users.dependencies import get_current_user
from src.modules.auth_users.models import User

router = APIRouter(prefix="/jobs", tags=["Tareas Asíncronas (SSE)"])


@router.get("/{job_id}")
async def get_job_status(
    job_id: str,
    _user: User = Depends(get_current_user),
) -> dict:
    """Consulta puntual del estado de una tarea Celery."""
    res = AsyncResult(job_id, app=celery_app)
    meta = res.info if isinstance(res.info, dict) else {}
    return {
        "job_id": job_id,
        "status": res.status,
        "progress": meta.get("progress", 100 if res.ready() else 0),
        "message": meta.get("message", res.status),
        "result": res.result if res.successful() else None,
    }


@router.get("/{job_id}/events")
async def stream_job_events(job_id: str) -> StreamingResponse:
    """Canal Server-Sent Events (SSE) con avance porcentual en tiempo real (RNF-03)."""

    async def event_generator() -> AsyncGenerator[str, None]:
        for _ in range(120):
            res = AsyncResult(job_id, app=celery_app)
            meta = res.info if isinstance(res.info, dict) else {}
            payload = {
                "job_id": job_id,
                "status": res.status,
                "progress": meta.get("progress", 100 if res.successful() else 0),
                "message": meta.get("message", res.status),
            }
            if res.successful() and isinstance(res.result, dict):
                payload["result"] = res.result
            elif res.failed():
                payload["error"] = str(res.result)

            yield f"data: {json.dumps(payload)}\n\n"
            if res.ready():
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(event_generator(), media_type="text/event-stream")
