"""
Shared fixtures. Tests never touch real services: GitHub, Redis and the Celery queue are
replaced, and the database is a temporary SQLite file shared by the API and the workers.
"""

import os

# Set before the app is imported, so a local .env with real keys is never used
os.environ.update(
    DATABASE_URL="postgresql+asyncpg://unused:unused@localhost:1/unused",
    REDIS_URL="redis://localhost:1/0",
    CELERY_BROKER_URL="redis://localhost:1/0",
    CELERY_RESULT_BACKEND="redis://localhost:1/1",
    GITHUB_TOKEN="test-token",
    GROQ_API_KEY="test-key",
    ADMIN_API_KEY="",
    SENTRY_DSN_BACKEND="",
    LANGCHAIN_TRACING_V2="false",
)

from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_db, get_github_client
from app.models.base import Base
from app.workers import index_repo
from main import app

GH_USER = {
    "login": "testuser",
    "name": "Test User",
    "avatar_url": "https://github.com/avatar.png",
    "bio": "A developer",
    "html_url": "https://github.com/testuser",
    "location": "Hyderabad",
    "company": None,
    "followers": 42,
    "following": 10,
    "public_repos": 2,
    "created_at": "2019-01-01T00:00:00Z",
}


def gh_repo(id: int = 1001, name: str = "awesome-api", **overrides) -> dict:
    return {
        "id": id,
        "name": name,
        "full_name": f"testuser/{name}",
        "description": "A FastAPI project",
        "html_url": f"https://github.com/testuser/{name}",
        "homepage": "https://example.com",
        "fork": True,
        "archived": True,
        "language": "Python",
        "stargazers_count": 12,
        "watchers_count": 12,
        "forks_count": 2,
        "open_issues_count": 1,
        "pushed_at": "2025-01-15T10:00:00Z",
        "created_at": "2024-01-01T00:00:00Z",
        "topics": ["fastapi", "python"],
        **overrides,
    }


class FakeGitHub:
    """Stands in for GitHubClient in both the API and the workers."""

    def __init__(self):
        self.repos = [gh_repo()]
        self.languages = {"awesome-api": {"Python": 14000}}
        self.broken: dict[str, Exception] = {}

    async def get_user(self, username):
        return GH_USER if username == "testuser" else None

    def get_repos_sync(self, username):
        return self.repos

    def get_languages_sync(self, username, repo):
        if repo in self.broken:
            raise self.broken[repo]
        return self.languages.get(repo, {})

    def get_commit_count_sync(self, username, repo):
        return 47

    def get_repo_signals_sync(self, username, repo):
        return {
            "has_readme": True,
            "has_tests": True,
            "has_ci": True,
            "has_docker": True,
            "has_license": False,
            "has_contributing": True,
        }


@pytest.fixture
def github():
    return FakeGitHub()


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    return path


@pytest.fixture
def sync_db(db_path):
    """Session factory for checking what the workers saved."""
    engine = create_engine(f"sqlite:///{db_path}")
    yield sessionmaker(engine)
    engine.dispose()


@pytest.fixture
def queued(monkeypatch):
    """Records queued tasks instead of sending them to Redis."""
    tasks = MagicMock()
    monkeypatch.setattr("app.api.routes.analyze.index_developer.delay", tasks.index)
    monkeypatch.setattr("app.workers.analysis_agent.analyse_developer.delay", tasks.analyse)
    monkeypatch.setattr("app.workers.embed_repo.embed_repo.delay", tasks.embed)
    return tasks


@pytest.fixture
def published(monkeypatch):
    """Progress events the workers sent."""
    events: list[dict] = []
    monkeypatch.setattr(index_repo, "_publish", lambda username, payload: events.append(payload))
    return events


@pytest.fixture
def run_index(sync_db, github, queued, published, monkeypatch):
    """Run the real indexing tasks in this process, including Celery's retries."""
    monkeypatch.setattr(index_repo, "SyncSessionLocal", sync_db)
    monkeypatch.setattr(index_repo, "GitHubClient", lambda token: github)

    def run(developer_id: int, job_id: int):
        results = [
            index_repo.index_single_repo.apply(
                args=(developer_id, job_id, "testuser", repo)
            ).get()  # raises if the task raised, as a failed chord member would
            for repo in github.repos
        ]
        index_repo.on_indexing_complete(
            results, developer_id, job_id, "testuser", len(github.repos)
        )

    return run


@pytest.fixture
def request_counts(monkeypatch):
    """Redis counters for the rate limiter, kept in a dict."""
    counts: dict[str, int] = {}

    def count(key, window):
        counts[key] = counts.get(key, 0) + 1
        return counts[key]

    monkeypatch.setattr("app.services.rate_limit._count", count)
    return counts


@pytest_asyncio.fixture
async def client(db_path, github, queued, request_counts):
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_github_client] = lambda: github
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest_asyncio.fixture
async def indexed(client, run_index):
    """A developer who has been through the whole indexing flow."""
    response = await client.post("/api/analyze", json={"github_username": "testuser"})
    data = response.json()
    run_index(data["developer_id"], data["job_id"])
    return data
