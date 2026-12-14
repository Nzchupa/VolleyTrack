"""FastAPI application factory.

DE: FastAPI-Anwendungs-Factory.
"""

from __future__ import annotations

from fastapi import FastAPI

from volleytrack import __version__
from volleytrack.api.router import api_router
from volleytrack.core.config import Settings, get_settings
from volleytrack.core.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI app.

    DE: Die FastAPI-App bauen.
    """
    settings = settings or get_settings()
    configure_logging(settings.LOG_LEVEL)

    app = FastAPI(title="VolleyTrack", version=__version__)
    app.include_router(api_router, prefix="/api")
    return app


app = create_app()
