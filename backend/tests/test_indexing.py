"""The Celery indexing tasks: what gets saved, and what happens when GitHub fails."""

import httpx
import pytest

from app.models.profile import Developer, IndexingJob, IndexStatus, ProfileSnapshot, Repo
from app.workers import index_repo
from app.workers.celery_app import celery_app
from tests.conftest import gh_repo

SERVER_ERROR = httpx.ConnectError("GitHub is down")


async def start(client):
    response = await client.post("/api/analyze", json={"github_username": "testuser"})
    return response.json()["developer_id"], response.json()["job_id"]


async def test_first_index_saves_every_field(client, indexed, sync_db):
    with sync_db() as db:
        repo = db.query(Repo).one()
        assert repo.github_url == "https://github.com/testuser/awesome-api"
        assert repo.homepage_url == "https://example.com"
        assert repo.is_fork and repo.is_archived
        assert repo.topics == ["fastapi", "python"]
        assert repo.github_created_at.year == 2024
        assert repo.has_contributing
        assert repo.all_languages == {"Python": 14000}


async def test_reindex_updates_instead_of_duplicating(client, indexed, github, run_index, sync_db):
    github.repos = [gh_repo(stargazers_count=99)]
    run_index(indexed["developer_id"], indexed["job_id"])
    with sync_db() as db:
        assert db.query(Repo).one().stars == 99


async def test_one_failing_repo_does_not_block_the_job(
    client, github, run_index, queued, published, sync_db
):
    github.repos = [gh_repo(1, "good"), gh_repo(2, "bad")]
    github.broken = {"bad": SERVER_ERROR}
    developer_id, job_id = await start(client)
    run_index(developer_id, job_id)

    with sync_db() as db:
        job = db.get(IndexingJob, job_id)
        assert job.status == IndexStatus.done
        assert "bad" in job.error_message
        assert db.get(Developer, developer_id).index_status == IndexStatus.done
        # No row at all: an unreadable repo must not be graded as if it had no tests or CI
        assert [r.name for r in db.query(Repo)] == ["good"]
        assert db.query(ProfileSnapshot).count() == 1
    assert published[-1] == {"type": "done", "repos_done": 1, "repos_total": 2}


async def test_failed_reindex_keeps_the_last_good_grade(
    client, indexed, github, run_index, sync_db
):
    github.broken = {"awesome-api": SERVER_ERROR}
    run_index(indexed["developer_id"], indexed["job_id"])
    with sync_db() as db:
        assert db.query(Repo).one().health_grade.value == "A"


async def test_all_repos_failing_is_an_error(client, github, run_index, queued, published, sync_db):
    github.broken = {"awesome-api": SERVER_ERROR}
    developer_id, job_id = await start(client)
    run_index(developer_id, job_id)
    with sync_db() as db:
        assert db.get(Developer, developer_id).index_status == IndexStatus.error
    assert published[-1]["type"] == "error"
    queued.analyse.assert_not_called()


async def test_failing_to_list_repos_marks_the_developer_as_error(
    client, github, run_index, published, sync_db, monkeypatch
):
    def fail(username):
        raise SERVER_ERROR

    monkeypatch.setattr(github, "get_repos_sync", fail)
    developer_id, job_id = await start(client)
    index_repo.index_developer.apply(args=(developer_id, job_id))
    with sync_db() as db:
        assert db.get(Developer, developer_id).index_status == IndexStatus.error
    assert [e["type"] for e in published].count("error") == 1  # only after the last retry


async def test_developer_without_repos_finishes(client, github, run_index, sync_db):
    github.repos = []
    developer_id, job_id = await start(client)
    index_repo.index_developer.apply(args=(developer_id, job_id))
    with sync_db() as db:
        assert db.get(Developer, developer_id).index_status == IndexStatus.done


async def test_finished_repos_are_queued_for_embedding(client, indexed, queued, sync_db):
    """Without this, chat has no code to search."""
    with sync_db() as db:
        queued.embed.assert_called_once_with(db.query(Repo).one().id)


@pytest.mark.parametrize("module", ["index_repo", "embed_repo", "analysis_agent"])
def test_worker_loads_every_task_module(module):
    assert f"app.workers.{module}" in celery_app.conf.include
