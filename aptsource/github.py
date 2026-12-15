"""Reads releases and downloads release assets from GitHub.

`ReleaseSource` is the interface the fetcher depends on; `GitHub` is the real
one, and tests pass a fake. The token (when given) is sent to the API only,
never with an asset download, so it cannot follow a redirect to another host.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

API = "https://api.github.com"
MAX_ASSET_BYTES = 50 * 1024 * 1024
MAX_API_BYTES = 5 * 1024 * 1024
TIMEOUT_SECONDS = 30


class GitHubError(Exception):
    """GitHub could not be read, or answered with something unexpected."""


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    digest: str  # "sha256:<hex>", as GitHub reports it; "" when absent
    url: str


@dataclass(frozen=True)
class Release:
    tag: str
    draft: bool
    prerelease: bool
    published_at: str  # ISO 8601, "" for a draft
    assets: tuple[Asset, ...]


class ReleaseSource(Protocol):
    def releases(self, repo: str) -> list[Release]: ...

    def download(self, asset: Asset) -> bytes: ...


Opener = Callable[..., object]


class GitHub:
    def __init__(self, token: str | None = None, opener: Opener = urllib.request.urlopen) -> None:
        self._token = token
        self._open = opener

    def releases(self, repo: str) -> list[Release]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        url = f"{API}/repos/{repo}/releases?per_page=30"
        body = self._get(url, headers, MAX_API_BYTES)
        try:
            return [_release(item) for item in json.loads(body)]
        except (ValueError, KeyError, TypeError) as exc:
            raise GitHubError(f"{repo}: unexpected releases answer: {exc}") from exc

    def download(self, asset: Asset) -> bytes:
        if asset.size > MAX_ASSET_BYTES:
            raise GitHubError(f"{asset.name}: {asset.size} bytes is over the limit")
        return self._get(asset.url, {"Accept": "application/octet-stream"}, MAX_ASSET_BYTES)

    def _get(self, url: str, headers: dict[str, str], limit: int) -> bytes:
        # urlopen also opens file: and ftp: URLs; an API answer must not be
        # able to point a download at the runner's own files.
        if not url.startswith("https://"):
            raise GitHubError(f"refusing a non-https URL: {url!r}")
        request = urllib.request.Request(url, headers=headers)  # noqa: S310 (https only, above)
        try:
            with self._open(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read(limit + 1)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GitHubError(f"GET {url}: {exc}") from exc
        if len(body) > limit:
            raise GitHubError(f"GET {url}: answer is over {limit} bytes")
        return body


def _release(item: dict) -> Release:
    return Release(
        tag=str(item["tag_name"]),
        draft=bool(item["draft"]),
        prerelease=bool(item["prerelease"]),
        published_at=item.get("published_at") or "",
        assets=tuple(
            Asset(
                name=str(a["name"]),
                size=int(a["size"]),
                digest=a.get("digest") or "",
                url=str(a["browser_download_url"]),
            )
            for a in item["assets"]
        ),
    )
