"""
GitHub REST API client.

The API process only needs get_user (async). Celery workers use the *_sync methods.

A 404 means "not there". Any other error (rate limit, 5xx, timeout) is raised, so a
failed request is never mistaken for a missing file.
"""

import base64
import os
import re
import time
from typing import Any

import httpx

README_NAMES = {"readme", "readme.md", "readme.rst", "readme.txt"}
LICENSE_NAMES = {"license", "license.md", "license.txt", "licence", "licence.md", "copying"}
CONTRIBUTING_NAMES = {"contributing.md", "contributing.rst", "contributing"}
DOCKER_NAMES = {"dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yaml"}
CI_FILES = {".travis.yml", ".circleci/config.yml", ".gitlab-ci.yml", "jenkinsfile"}

TEST_DIRS = {"test", "tests", "__tests__", "spec"}
TEST_CONFIGS = {"pytest.ini", "jest.config.js", "jest.config.ts", "vitest.config.ts"}
TEST_FILE = re.compile(r"^test_.+\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$")
# Code that was copied in, not written for the repo
VENDORED_DIRS = {"node_modules", "vendor", ".venv", "venv", "site-packages"}


def detect_signals(paths: list[str]) -> dict[str, bool]:
    """Work out the health signals from every file path in a repo."""
    signals = {
        "has_readme": False,
        "has_tests": False,
        "has_ci": False,
        "has_docker": False,
        "has_license": False,
        "has_contributing": False,
    }
    for path in paths:
        lower = path.lower()
        *dirs, name = lower.split("/")
        if VENDORED_DIRS.intersection(dirs):
            continue

        # These only count at the top level
        if not dirs:
            signals["has_readme"] |= name in README_NAMES
            signals["has_license"] |= name in LICENSE_NAMES
        if not dirs or dirs == [".github"]:
            signals["has_contributing"] |= name in CONTRIBUTING_NAMES
        signals["has_ci"] |= lower in CI_FILES or (
            dirs == [".github", "workflows"] and name.endswith((".yml", ".yaml"))
        )

        # These count at any depth, e.g. backend/tests or services/api/Dockerfile
        signals["has_docker"] |= name in DOCKER_NAMES
        signals["has_tests"] |= bool(
            TEST_DIRS.intersection(dirs) or name in TEST_CONFIGS or TEST_FILE.search(name)
        )
    return signals


# Celery hands a task out again if it waits longer than Redis's one-hour visibility timeout
MAX_WAIT = 3000


def rate_limit_wait(exc: Exception) -> int | None:
    """Seconds to wait if GitHub rate-limited us, or None for any other error."""
    if not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code not in (403, 429):
        return None
    headers = exc.response.headers
    if headers.get("retry-after", "").isdigit():
        return min(MAX_WAIT, int(headers["retry-after"]))
    if headers.get("x-ratelimit-remaining") == "0":
        reset = headers.get("x-ratelimit-reset", "")
        if not reset.isdigit():
            return 60
        return min(MAX_WAIT, max(1, int(reset) - int(time.time())))
    return 60 if exc.response.status_code == 429 else None


class GitHubClient:
    BASE_URL = "https://api.github.com"
    # How many repos to fetch per page (max 100)
    PER_PAGE = 100

    def __init__(self, token: str) -> None:
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    # ── Internal helper ───────────────────────────────────

    async def _get(self, path: str, params: dict | None = None) -> Any:
        """Make a GET request. Returns parsed JSON."""
        async with httpx.AsyncClient(
            base_url=self.BASE_URL,
            headers=self._headers,
            timeout=30.0,
        ) as client:
            response = await client.get(path, params=params)
            response.raise_for_status()
            return response.json()

    def _get_sync(self, path: str, params: dict | None = None, timeout: float = 30.0) -> Any:
        """Make a GET request synchronously. Returns parsed JSON."""
        with httpx.Client(
            base_url=self.BASE_URL,
            headers=self._headers,
            timeout=timeout,
        ) as client:
            response = client.get(path, params=params)
            response.raise_for_status()
            return response.json()

    # ── Public methods ────────────────────────────────────

    async def get_user(self, username: str) -> dict | None:
        """
        Fetch a GitHub user's public profile.
        Returns None if the user doesn't exist (404).
        Returns: { login, name, avatar_url, bio, company, location,
                   followers, following, public_repos, created_at, ... }
        """
        try:
            return await self._get(f"/users/{username}")
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return None
            raise

    def get_repos_sync(self, username: str) -> list[dict[str, Any]]:
        """Fetch all public repos synchronously (for Celery workers)."""
        repos = []
        page = 1
        while True:
            batch = self._get_sync(
                f"/users/{username}/repos",
                params={"per_page": 100, "page": page, "type": "public", "sort": "updated"},
            )
            if not batch:
                break
            repos.extend(batch)
            page += 1
            if len(batch) < 100:
                break
        return repos

    def get_languages_sync(self, username: str, repo_name: str) -> dict[str, int]:
        """Fetch language breakdown synchronously."""
        try:
            return self._get_sync(f"/repos/{username}/{repo_name}/languages", timeout=15)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return {}
            raise

    def get_commit_count_sync(self, username: str, repo_name: str) -> int:
        """
        Commits on the default branch.

        Asks for one commit per page, so the last page number is the commit count.
        """
        with httpx.Client(base_url=self.BASE_URL, headers=self._headers, timeout=15) as client:
            resp = client.get(f"/repos/{username}/{repo_name}/commits", params={"per_page": 1})
        if resp.status_code in (404, 409):  # 409 = empty repo
            return 0
        resp.raise_for_status()
        match = re.search(r'[?&]page=(\d+)[^>]*>;\s*rel="last"', resp.headers.get("link", ""))
        return int(match.group(1)) if match else len(resp.json())

    def get_tree_sync(self, username: str, repo_name: str) -> list[dict[str, Any]]:
        """Every file in the repo, in one request. Empty repos return []."""
        try:
            return self._get_sync(
                f"/repos/{username}/{repo_name}/git/trees/HEAD", params={"recursive": "1"}
            ).get("tree", [])
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (404, 409):
                return []
            raise

    def get_repo_signals_sync(self, username: str, repo_name: str) -> dict[str, bool]:
        """Detect README, tests, CI, Docker, license and contributing guide."""
        tree = self.get_tree_sync(username, repo_name)
        return detect_signals([item["path"] for item in tree if item.get("type") == "blob"])

    def get_repo_files_sync(
        self,
        owner: str,
        repo: str,
        extensions: set[str],
        skip_paths: set[str],
        max_files: int,
    ) -> list[tuple[str, str, str]]:
        """
        Returns list of (file_path, content, language) tuples.
        Language is inferred from extension.
        """
        EXT_TO_LANG = {
            ".py": "Python",
            ".js": "JavaScript",
            ".ts": "TypeScript",
            ".tsx": "TypeScript",
            ".jsx": "JavaScript",
            ".go": "Go",
            ".rs": "Rust",
            ".java": "Java",
            ".rb": "Ruby",
            ".php": "PHP",
            ".cs": "C#",
            ".cpp": "C++",
            ".c": "C",
            ".swift": "Swift",
            ".kt": "Kotlin",
            ".sh": "Shell",
            ".yaml": "YAML",
            ".yml": "YAML",
            ".toml": "TOML",
        }

        tree = self.get_tree_sync(owner, repo)

        results: list[tuple[str, str, str]] = []
        candidates: list[tuple[str, str]] = []

        for item in tree:
            if item.get("type") != "blob":
                continue

            path = item["path"]

            if any(part in skip_paths for part in path.split("/")):
                continue

            ext = os.path.splitext(path)[1].lower()
            if ext not in extensions:
                continue

            candidates.append((path, ext))
            if len(candidates) >= max_files:
                break

        for path, ext in candidates:
            try:
                item = self._get_sync(
                    f"/repos/{owner}/{repo}/contents/{path}",
                    timeout=30,
                )
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    continue
                raise

            if item.get("encoding") != "base64":
                continue

            try:
                content = base64.b64decode(item["content"]).decode(
                    "utf-8",
                    errors="replace",
                ).replace("\x00", "")  # Postgres text cannot hold NUL bytes
            except Exception:
                continue

            results.append((path, content, EXT_TO_LANG.get(ext, "text")))

        return results
