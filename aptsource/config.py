"""Reads and validates source.toml: the source's identity and its tweaks.

Every key is checked, unknown ones included, so a typo ("prerelease" for
"prereleases") fails the build instead of being silently ignored.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
# Debian policy for package names; it also goes into a URL path.
PACKAGE = re.compile(r"[a-z0-9][a-z0-9.+-]+")
URL = re.compile(r"https://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._~-]+)*/")
MAX_TEXT = 200


class ConfigError(Exception):
    """source.toml is missing, unreadable or invalid."""


@dataclass(frozen=True)
class Site:
    url: str
    label: str
    description: str


@dataclass(frozen=True)
class Tweak:
    repo: str
    package: str
    prereleases: bool = False
    enabled: bool = True


@dataclass(frozen=True)
class Config:
    site: Site
    tweaks: tuple[Tweak, ...]

    @property
    def enabled(self) -> tuple[Tweak, ...]:
        return tuple(t for t in self.tweaks if t.enabled)


def load(path: Path) -> Config:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    return parse(data)


def parse(data: dict) -> Config:
    _check_keys(data, where="source.toml", required={"site", "tweak"}, optional=set())
    site = _site(data["site"])
    raw = data["tweak"]
    if not isinstance(raw, list) or not raw:
        raise ConfigError("source.toml: [[tweak]] must list at least one tweak")
    tweaks = tuple(_tweak(i, table) for i, table in enumerate(raw, 1))
    for field in ("package", "repo"):
        values = [getattr(t, field).lower() for t in tweaks]
        twice = sorted({v for v in values if values.count(v) > 1})
        if twice:
            raise ConfigError(f"source.toml: {field} listed twice: {', '.join(twice)}")
    if not any(t.enabled for t in tweaks):
        raise ConfigError("source.toml: no tweak is enabled")
    return Config(site=site, tweaks=tweaks)


def _site(table: object) -> Site:
    _check_keys(table, where="[site]", required={"url", "label", "description"})
    url = table["url"]
    if not isinstance(url, str) or not URL.fullmatch(url):
        raise ConfigError(f"[site] url must be https:// and end with /, got {url!r}")
    return Site(
        url=url,
        label=_text(table["label"], "[site] label"),
        description=_text(table["description"], "[site] description"),
    )


def _tweak(number: int, table: object) -> Tweak:
    where = f"[[tweak]] #{number}"
    _check_keys(
        table,
        where=where,
        required={"repo", "package"},
        optional={"prereleases", "enabled"},
    )
    repo, package = table["repo"], table["package"]
    if not isinstance(repo, str) or not REPO.fullmatch(repo):
        raise ConfigError(f"{where}: repo must be owner/name, got {repo!r}")
    if not isinstance(package, str) or not PACKAGE.fullmatch(package):
        raise ConfigError(f"{where}: package is not a Debian package name: {package!r}")
    flags = {}
    for key in ("prereleases", "enabled"):
        if key in table:
            if not isinstance(table[key], bool):
                raise ConfigError(f"{where}: {key} must be true or false")
            flags[key] = table[key]
    return Tweak(repo=repo, package=package, **flags)


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where} must be non-empty text")
    if "\n" in value or len(value) > MAX_TEXT:
        raise ConfigError(f"{where} must be one line of at most {MAX_TEXT} characters")
    return value.strip()


def _check_keys(
    table: object, *, where: str, required: set[str], optional: set[str] = frozenset()
) -> None:
    if not isinstance(table, dict):
        raise ConfigError(f"{where} must be a table")
    missing = sorted(required - table.keys())
    if missing:
        raise ConfigError(f"{where}: missing {', '.join(missing)}")
    unknown = sorted(table.keys() - required - optional)
    if unknown:
        raise ConfigError(f"{where}: unknown key {', '.join(unknown)}")
