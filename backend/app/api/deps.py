"""
Shared FastAPI dependencies.
Inject these via Depends() in route functions.
"""

import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import get_db
from app.services.github import GitHubClient

# ── Database ─────────────────────────────────────────────

DbSession = Annotated[AsyncSession, Depends(get_db)]

# ── GitHub client ─────────────────────────────────────────


def get_github_client() -> GitHubClient:
    return GitHubClient(token=settings.GITHUB_TOKEN)


GitHubDep = Annotated[GitHubClient, Depends(get_github_client)]

# ── Admin ─────────────────────────────────────────────────


def require_admin(x_admin_key: Annotated[str, Header()] = "") -> None:
    """Allow the request only with the right X-Admin-Key. No key configured = no access."""
    expected = settings.ADMIN_API_KEY
    if not expected or not secrets.compare_digest(x_admin_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Admin key required")
