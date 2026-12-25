"""Top-level API router: aggregates all endpoint routers.

DE: Übergeordneter API-Router, der alle Endpunkt-Router bündelt.
"""

from fastapi import APIRouter

from volleytrack.api import (
    actions,
    analysis,
    anchors,
    auth,
    backups,
    calibration,
    demo,
    events,
    exports,
    health,
    jobs,
    lineups,
    me,
    notes,
    processing,
    rallies,
    review,
    score_check,
    settings,
    stats,
    teams,
    track_edits,
    videos,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(me.router)
api_router.include_router(teams.router)
api_router.include_router(events.router)
api_router.include_router(videos.router)
api_router.include_router(processing.router)
api_router.include_router(calibration.router)
api_router.include_router(jobs.router)
api_router.include_router(exports.router)
api_router.include_router(analysis.router)
api_router.include_router(rallies.router)
api_router.include_router(review.router)
api_router.include_router(score_check.router)
api_router.include_router(track_edits.router)
api_router.include_router(lineups.router)
api_router.include_router(anchors.router)
api_router.include_router(actions.router)
api_router.include_router(notes.router)
api_router.include_router(settings.router)
api_router.include_router(stats.router)
api_router.include_router(backups.router)
api_router.include_router(demo.router)
