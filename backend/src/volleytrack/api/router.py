"""Top-level API router: aggregates all endpoint routers.

DE: Übergeordneter API-Router, der alle Endpunkt-Router bündelt.
"""

from fastapi import APIRouter

from volleytrack.api import health, me

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(me.router)
