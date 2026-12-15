"""GET /api/profile/{username}, after a real indexing run."""


async def test_returns_developer_repos_and_stats(client, indexed):
    response = await client.get("/api/profile/testuser")
    assert response.status_code == 200
    data = response.json()

    assert data["developer"]["display_name"] == "Test User"
    assert data["developer"]["index_status"] == "done"
    assert [r["name"] for r in data["repos"]] == ["awesome-api"]
    assert data["repos"][0]["health_grade"] == "A"  # 20 + 25 + 20 + 15, last push over a year ago
    assert data["stats"]["total_repos"] == 1
    assert data["stats"]["primary_language"] == "Python"
    assert data["stats"]["grade_counts"] == {"A": 1, "B": 0, "C": 0}


async def test_unknown_developer_is_404(client):
    assert (await client.get("/api/profile/nobody_xyz_123")).status_code == 404


async def test_username_is_case_insensitive(client, indexed):
    assert (await client.get("/api/profile/TESTUSER")).status_code == 200


async def test_languages_are_weighted_by_size_not_by_repo(client, github, run_index):
    """A tiny repo must not count as much as a large one."""
    from tests.conftest import gh_repo

    github.repos = [gh_repo(1, "big"), gh_repo(2, "tiny")]
    github.languages = {"big": {"Python": 99_000}, "tiny": {"Shell": 1_000}}
    job = (await client.post("/api/analyze", json={"github_username": "testuser"})).json()
    run_index(job["developer_id"], job["job_id"])

    stats = (await client.get("/api/profile/testuser")).json()["stats"]
    assert stats["language_percentages"] == {"Python": 99.0, "Shell": 1.0}
