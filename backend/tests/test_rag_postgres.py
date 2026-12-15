"""
Embedding and retrieval against real Postgres with pgvector.

SQLite has no vector search, so this is skipped unless TEST_DATABASE_URL is set to an empty
database that may be wiped. Only the embedding model is faked.
"""

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.ai.rag import retriever
from app.models.base import Base
from app.models.embedding import VECTOR_DIM, CodeChunk
from app.models.profile import Developer, Repo
from app.workers import embed_repo as worker

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set"),
]

FILES = [
    ("auth.py", "def login(user):\n    return token", "Python"),
    ("parser.py", "def parse(html):\n    return tree", "Python"),
]


def fake_embed(texts):
    """Texts about login point one way, everything else another."""
    return [[1.0 if i == ("login" in t) else 0.0 for i in range(VECTOR_DIM)] for t in texts]


@pytest.fixture
def pg(monkeypatch):
    engine = create_engine(URL.replace("+asyncpg", "+psycopg2"))
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    calls = []

    class FakeGitHub:
        def __init__(self, token): ...

        def get_repo_files_sync(self, owner, name, *args):
            calls.append((owner, name))
            return FILES

    monkeypatch.setattr(worker, "SyncSessionLocal", sessionmaker(engine))
    monkeypatch.setattr(worker, "GitHubClient", FakeGitHub)
    monkeypatch.setattr(worker.embedder, "embed", fake_embed)
    monkeypatch.setattr(retriever.embedder, "embed_one", lambda t: fake_embed([t])[0])

    session = sessionmaker(engine)()
    session.info["github_calls"] = calls
    yield session
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def add_repo(session, username, github_id):
    developer = Developer(github_username=username)
    repo = Repo(github_id=github_id, name="app", full_name=f"{username}/app", description="An app")
    developer.repos.append(repo)
    session.add(developer)
    session.commit()
    return developer.id, repo.id


async def test_embeds_a_repo_and_finds_the_relevant_code(pg):
    alice, alice_repo = add_repo(pg, "alice", 1)
    _, bob_repo = add_repo(pg, "bob", 2)
    for repo_id in (alice_repo, bob_repo):
        assert worker.embed_repo.apply(args=(repo_id,)).get() == {"ok": True, "chunks": 3}
    assert pg.info["github_calls"] == [("alice", "app"), ("bob", "app")]

    engine = create_async_engine(URL)
    async with AsyncSession(engine) as db:
        chunks = await retriever.retrieve("how does login work", str(alice), db)
    await engine.dispose()

    # Only the matching file, and only from this developer's repo
    assert [(c.repo_name, c.file_path) for c in chunks] == [("app", "auth.py")]


def test_embedding_again_replaces_the_old_chunks(pg):
    _, repo_id = add_repo(pg, "alice", 1)
    worker.embed_repo.apply(args=(repo_id,)).get()
    worker.embed_repo.apply(args=(repo_id,)).get()
    assert pg.query(CodeChunk).count() == 3
