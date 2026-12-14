"""Health check endpoint.

DE: Health-Check-Endpunkt.
"""

from fastapi import APIRouter

from volleytrack import __version__

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness probe — returns ok when the API is up.

    DE: Liveness-Probe — liefert ok, wenn die API läuft.
    """
    return {"status": "ok", "version": __version__}
