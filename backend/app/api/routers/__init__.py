from fastapi import APIRouter

from app.api.routers import (
    admin,
    evaluation,
    findings,
    health,
    me,
    objects,
    reports,
    scoring,
    streams,
    tasks,
    videos,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(objects.router)
api_router.include_router(tasks.router)
api_router.include_router(findings.router)
api_router.include_router(reports.router)
api_router.include_router(scoring.router)
api_router.include_router(evaluation.router)
api_router.include_router(videos.router)
api_router.include_router(streams.router)
api_router.include_router(admin.router)
