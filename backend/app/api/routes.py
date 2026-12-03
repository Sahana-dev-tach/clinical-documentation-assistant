"""HTTP routes for the backend API."""

from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
def get_health() -> dict[str, str]:
    """Report that the API process is responding."""
    return {"status": "ok", "message": "Backend is running."}
