"""Picks each tweak's newest release, downloads its .deb and verifies it.

A downloaded .deb is accepted only when:
  - it is the release's single .deb asset, served from that repo's releases;
  - its SHA-256 equals the digest GitHub recorded when the asset was uploaded;
  - its control file's Package is the one source.toml names for that repo,
    so one repo cannot publish over another tweak's package.

Any failure stops the whole build: publishing a source with a tweak missing
would make that tweak vanish from users' package managers. The source that
is live stays live until a build succeeds.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from aptsource.config import Tweak
from aptsource.github import Asset, Release, ReleaseSource
from aptsource.index import SAFE_NAME, RepoError, package_of

DIGEST = re.compile(r"sha256:([0-9a-f]{64})")


class FetchError(Exception):
    """A tweak has no usable release, or its .deb failed a check."""


@dataclass(frozen=True)
class Fetched:
    tweak: Tweak
    tag: str
    path: Path
    published: int  # Unix time the release was published


def choose_release(repo: str, releases: list[Release], prereleases: bool) -> Release:
    """The newest published release; pre-releases only when allowed."""
    candidates = [
        r for r in releases if not r.draft and r.published_at and (prereleases or not r.prerelease)
    ]
    if not candidates:
        kind = "release" if prereleases else "release that is not a pre-release"
        raise FetchError(f"{repo}: no published {kind}")
    return max(candidates, key=lambda r: _epoch(repo, r.published_at))


def choose_asset(repo: str, release: Release) -> Asset:
    """The release's one .deb, checked to come from `repo` and carry a digest."""
    debs = [a for a in release.assets if a.name.endswith(".deb")]
    if len(debs) != 1:
        raise FetchError(f"{repo} {release.tag}: expected one .deb asset, found {len(debs)}")
    asset = debs[0]
    if not SAFE_NAME.fullmatch(asset.name):
        raise FetchError(f"{repo} {release.tag}: unsafe asset name {asset.name!r}")
    prefix = f"https://github.com/{repo}/releases/download/".lower()
    if not asset.url.lower().startswith(prefix):
        raise FetchError(f"{repo} {release.tag}: {asset.name} is not served from {repo}")
    if not DIGEST.fullmatch(asset.digest):
        raise FetchError(f"{repo} {release.tag}: {asset.name} has no sha256 digest")
    return asset


def fetch(tweak: Tweak, client: ReleaseSource, debs_dir: Path) -> Fetched:
    release = choose_release(tweak.repo, client.releases(tweak.repo), tweak.prereleases)
    asset = choose_asset(tweak.repo, release)
    data = client.download(asset)
    want = DIGEST.fullmatch(asset.digest).group(1)
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise FetchError(f"{tweak.repo} {release.tag}: {asset.name} sha256 {got}, want {want}")
    path = debs_dir / asset.name
    if path.exists():
        raise FetchError(f"{asset.name}: two tweaks publish the same file name")
    path.write_bytes(data)
    try:
        package = package_of(path)
    except RepoError as exc:
        raise FetchError(f"{tweak.repo} {release.tag}: {exc}") from exc
    if package != tweak.package:
        raise FetchError(
            f"{tweak.repo} {release.tag}: {asset.name} is package {package!r}, "
            f"but source.toml lists {tweak.package!r} for this repo"
        )
    return Fetched(tweak, release.tag, path, _epoch(tweak.repo, release.published_at))


def fetch_all(tweaks: tuple[Tweak, ...], client: ReleaseSource, debs_dir: Path) -> list[Fetched]:
    return [fetch(tweak, client, debs_dir) for tweak in tweaks]


def _epoch(repo: str, stamp: str) -> int:
    try:
        return int(datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp())
    except ValueError as exc:
        raise FetchError(f"{repo}: bad published_at {stamp!r}") from exc
