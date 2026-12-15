"""python -m aptsource build --out _site [--config source.toml]

Reads source.toml, fetches every enabled tweak's newest .deb, and writes the
source into --out. Release's Date is the newest of those releases' publish
times, so rebuilding with no new release gives the same bytes.

GITHUB_TOKEN, when set, is used for the API only (a higher rate limit).
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

from aptsource import config, fetch, index
from aptsource.github import GitHub, GitHubError, ReleaseSource


def copy_static(static_dir: Path, out_dir: Path) -> None:
    """Copies the source's own files (its icon) into the site, top level only.

    Refuses to replace anything the build generated, so a stray file named
    Packages or index.html in static/ cannot overwrite the real one.
    """
    for path in sorted(static_dir.iterdir()):
        if not path.is_file():
            continue
        target = out_dir / path.name
        if target.exists():
            raise index.RepoError(f"{path}: would replace the generated {path.name}")
        shutil.copyfile(path, target)


def check_static(static_dir: Path) -> None:
    if not (static_dir / index.SOURCE_ICON).is_file():
        raise index.RepoError(f"{static_dir}: no {index.SOURCE_ICON}")


def build(
    config_path: Path, out_dir: Path, client: ReleaseSource, static_dir: Path
) -> list[fetch.Fetched]:
    cfg = config.load(config_path)
    check_static(static_dir)  # before any download or output
    with tempfile.TemporaryDirectory() as tmp:
        fetched = fetch.fetch_all(cfg.enabled, client, Path(tmp))
        epoch = max(f.published for f in fetched)
        index.build(Path(tmp), out_dir, cfg.site, epoch)
    copy_static(static_dir, out_dir)
    return fetched


def main(argv: list[str] | None = None, client: ReleaseSource | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aptsource")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("build", help="build the source from the tweaks' releases")
    cmd.add_argument("--config", type=Path, default=Path("source.toml"))
    cmd.add_argument("--out", type=Path, required=True, help="new or empty folder")
    cmd.add_argument("--static", type=Path, default=Path("static"), help="the source's own files")
    args = parser.parse_args(argv)

    client = client or GitHub(token=os.environ.get("GITHUB_TOKEN") or None)
    try:
        fetched = build(args.config, args.out, client, args.static)
    except (config.ConfigError, fetch.FetchError, GitHubError, index.RepoError) as exc:
        print(f"aptsource: {exc}", file=sys.stderr)
        return 1
    for f in fetched:
        print(f"aptsource: {f.tweak.package} {f.tag} ({f.path.name})")
    print(f"aptsource: {len(fetched)} package(s) -> {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
