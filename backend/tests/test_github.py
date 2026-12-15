"""GitHub client: finding signals in a file list, and telling "missing" from "failed"."""

import time

import httpx
import pytest

from app.services import github as gh
from app.services.github import GitHubClient, detect_signals, rate_limit_wait

RealClient = httpx.Client


@pytest.fixture
def respond(monkeypatch):
    """Make GitHub answer every request with the given response."""

    def set_response(*args, **kwargs):
        transport = httpx.MockTransport(lambda request: httpx.Response(*args, **kwargs))
        monkeypatch.setattr(gh.httpx, "Client", lambda **kw: RealClient(transport=transport, **kw))
        return GitHubClient("token")

    return set_response


def found(*paths):
    return {name for name, present in detect_signals(list(paths)).items() if present}


@pytest.mark.parametrize(
    "path",
    ["tests/test_a.py", "backend/tests/test_a.py", "src/Button.test.tsx", "pkg/server_test.go"],
)
def test_finds_tests_at_any_depth(path):
    assert "has_tests" in found(path)


@pytest.mark.parametrize(
    "path", ["src/latest.py", "src/contest.ts", "node_modules/lib/tests/a.js", "src/testing.md"]
)
def test_does_not_invent_tests(path):
    assert "has_tests" not in found(path)


def test_finds_the_other_signals():
    assert found("readme.md") == {"has_readme"}
    assert found("LICENSE") == {"has_license"}
    assert found(".github/workflows/ci.yml") == {"has_ci"}
    assert found("backend/Dockerfile") == {"has_docker"}
    assert found(".github/CONTRIBUTING.md") == {"has_contributing"}


def test_files_that_only_count_at_the_top_level():
    # GitHub only runs workflows from the root, and a nested README is not the repo's README
    assert found("deploy/.github/workflows/ci.yml", "docs/README.md", "lib/LICENSE") == set()


@pytest.mark.parametrize("status", [403, 429, 500, 502])
def test_github_errors_are_raised_not_read_as_missing_files(respond, status):
    with pytest.raises(httpx.HTTPStatusError):
        respond(status, json={}).get_repo_signals_sync("u", "r")


@pytest.mark.parametrize("status", [404, 409])
def test_empty_repo_has_no_signals(respond, status):
    assert not any(respond(status, json={}).get_repo_signals_sync("u", "r").values())


def test_commit_count_comes_from_the_last_page_number(respond):
    link = '<https://api.github.com/x?per_page=1&page=2>; rel="next", <https://api.github.com/x?per_page=1&page=321>; rel="last"'
    assert respond(200, json=[{}], headers={"link": link}).get_commit_count_sync("u", "r") == 321
    assert respond(200, json=[{}]).get_commit_count_sync("u", "r") == 1
    assert respond(409, json={}).get_commit_count_sync("u", "r") == 0


def error(status, **headers):
    headers = {k.replace("_", "-"): v for k, v in headers.items()}
    request = httpx.Request("GET", "https://api.github.com")
    response = httpx.Response(status, headers=headers, request=request)
    return httpx.HTTPStatusError("", request=request, response=response)


def test_rate_limit_wait():
    assert rate_limit_wait(error(429, retry_after="30")) == 30
    reset = str(int(time.time()) + 120)
    assert 110 < rate_limit_wait(error(403, x_ratelimit_remaining="0", x_ratelimit_reset=reset)) <= 120
    assert rate_limit_wait(error(429, retry_after="99999")) == gh.MAX_WAIT
    # Not rate limits, so Celery's normal retry delay applies
    assert rate_limit_wait(error(403)) is None
    assert rate_limit_wait(error(500)) is None
    assert rate_limit_wait(ValueError()) is None
