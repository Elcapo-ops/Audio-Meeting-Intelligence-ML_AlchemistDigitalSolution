"""Version 1 API router.

Resource routers are mounted here as modules land (meetings, jobs, transcripts,
insights, mom, demo). Keep this file free of route bodies.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routes import meta

api_router = APIRouter()
api_router.include_router(meta.router)
