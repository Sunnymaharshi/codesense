"""POST /api/analyze, the limits on it, and the admin key."""

from app.api.routes.analyze import INDEX_LIMIT
from app.core.config import settings
from app.models.profile import Developer


async def analyze(client, username="testuser", **params):
    return await client.post("/api/analyze", json={"github_username": username}, params=params)


async def test_creates_developer_and_queues_indexing(client, queued, sync_db):
    response = await analyze(client)

    assert response.status_code == 200
    data = response.json()
    queued.index.assert_called_once_with(str(data["developer_id"]), str(data["job_id"]))
    with sync_db() as db:
        developer = db.get(Developer, data["developer_id"])
        assert developer.github_username == "testuser"
        assert developer.github_url == "https://github.com/testuser"
        assert developer.location == "Hyderabad"
        assert developer.followers == 42
        assert developer.github_joined_at.year == 2019


async def test_unknown_user_is_404(client, queued):
    response = await analyze(client, "nobody")
    assert response.status_code == 404
    queued.index.assert_not_called()


async def test_second_request_does_not_start_a_second_job(client, queued):
    first = await analyze(client)
    second = await analyze(client, "TestUser")
    assert second.json()["developer_id"] == first.json()["developer_id"]
    assert second.json()["job_id"] is None
    assert queued.index.call_count == 1


async def test_force_cannot_bypass_the_rate_limit(client, queued):
    for _ in range(INDEX_LIMIT):
        assert (await analyze(client, force=True)).status_code == 200
    response = await analyze(client, force=True)
    assert response.status_code == 429
    assert "Retry-After" in response.headers
    assert queued.index.call_count == INDEX_LIMIT


async def test_answers_that_start_no_work_are_not_counted(client):
    for _ in range(INDEX_LIMIT + 5):
        assert (await analyze(client)).status_code == 200


async def test_admin_needs_the_right_key(client, monkeypatch):
    # No key configured: closed, even for an empty header
    assert (await client.get("/api/admin/stats", headers={"X-Admin-Key": ""})).status_code == 401

    monkeypatch.setattr(settings, "ADMIN_API_KEY", "secret")
    for path in ("/api/admin/stats", "/api/admin/calls"):
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers={"X-Admin-Key": "wrong"})).status_code == 401
        assert (await client.get(path, headers={"X-Admin-Key": "secret"})).status_code == 200
