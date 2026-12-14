"""Top-level API router: aggregates all endpoint routers.

DE: Übergeordneter API-Router, der alle Endpunkt-Router bündelt.
"""

from fastapi import APIRouter

from volleytrack.api import calibration, events, health, jobs, me, teams, videos

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(teams.router)
api_router.include_router(events.router)
api_router.include_router(videos.router)
api_router.include_router(calibration.router)
api_router.include_router(jobs.router)
