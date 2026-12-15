"""Test helpers: tiny synthetic .debs, a fake GitHub, a sample site."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from aptsource.config import Site, Tweak
from aptsource.github import Asset, Release

SITE = Site(url="https://example.github.io/", label="example", description="Example tweaks")
TWEAK = Tweak(repo="example/tiny", package="com.example.tiny")


def control(package: str = "com.example.tiny", version: str = "1.0.0", **extra: str) -> str:
    fields = {
        "Package": package,
        "Name": "Tiny Example",
        "Version": version,
        "Architecture": "iphoneos-arm64",
        "Description": "A tiny synthetic package.\n Its second line.",
        "Maintainer": "example <example@users.noreply.github.com>",
        "Author": "example <example@users.noreply.github.com>",
        "Section": "Tweaks",
        "Depends": "firmware (>= 15.0)",
    }
    fields.update(extra)
    return "".join(f"{k}: {v}\n" for k, v in fields.items() if v is not None)


def build_deb(directory: Path, filename: str, control_text: str) -> Path:
    """A minimal .deb (debian-binary, control.tar.gz, data.tar.gz)."""
    work = Path(tempfile.mkdtemp())
    try:
        (work / "ctrl").mkdir()
        (work / "ctrl" / "control").write_text(control_text)
        (work / "data").mkdir()
        (work / "data" / "hello.txt").write_text("hello\n")
        (work / "debian-binary").write_text("2.0\n")
        env = dict(os.environ, COPYFILE_DISABLE="1")  # no macOS ._ files
        for name, src, member in (
            ("control.tar.gz", "ctrl", "./control"),
            ("data.tar.gz", "data", "."),
        ):
            subprocess.run(["tar", "-czf", name, "-C", src, member], cwd=work, env=env, check=True)
        out = directory / filename
        # S: no symbol table (macOS ar would otherwise put __.SYMDEF first).
        subprocess.run(
            ["ar", "rcS", str(out), "debian-binary", "control.tar.gz", "data.tar.gz"],
            cwd=work,
            check=True,
            capture_output=True,
        )
        return out
    finally:
        shutil.rmtree(work)


def deb_bytes(control_text: str, filename: str = "tiny.deb") -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        return build_deb(Path(tmp), filename, control_text).read_bytes()


def asset_for(repo: str, tag: str, name: str, data: bytes) -> Asset:
    return Asset(
        name=name,
        size=len(data),
        digest="sha256:" + hashlib.sha256(data).hexdigest(),
        url=f"https://github.com/{repo}/releases/download/{tag}/{name}",
    )


def release(
    tag: str,
    assets: tuple[Asset, ...] = (),
    *,
    published_at: str = "2026-12-15T10:00:00Z",
    prerelease: bool = False,
    draft: bool = False,
) -> Release:
    return Release(
        tag=tag,
        draft=draft,
        prerelease=prerelease,
        published_at=published_at,
        assets=assets,
    )


class FakeGitHub:
    """A ReleaseSource that serves canned releases and asset bytes."""

    def __init__(self) -> None:
        self.releases_by_repo: dict[str, list[Release]] = {}
        self.blobs: dict[str, bytes] = {}

    def publish(self, repo: str, tag: str, data: bytes, name: str, **kwargs) -> Release:
        asset = asset_for(repo, tag, name, data)
        self.blobs[asset.url] = data
        rel = release(tag, (asset,), **kwargs)
        self.releases_by_repo.setdefault(repo, []).append(rel)
        return rel

    def releases(self, repo: str) -> list[Release]:
        return list(self.releases_by_repo.get(repo, []))

    def download(self, asset: Asset) -> bytes:
        return self.blobs[asset.url]
