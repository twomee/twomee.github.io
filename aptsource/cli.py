"""python -m aptsource build --out _site [--config source.toml]

Reads source.toml, fetches every enabled tweak's newest .deb, and writes the
source into --out. Release's Date is the newest of those releases' publish
times, so rebuilding with no new release gives the same bytes.

GITHUB_TOKEN, when set, is used for the API only (a higher rate limit).
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from aptsource import config, fetch, index
from aptsource.github import GitHub, GitHubError, ReleaseSource


def build(config_path: Path, out_dir: Path, client: ReleaseSource) -> list[fetch.Fetched]:
    cfg = config.load(config_path)
    with tempfile.TemporaryDirectory() as tmp:
        fetched = fetch.fetch_all(cfg.enabled, client, Path(tmp))
        epoch = max(f.published for f in fetched)
        index.build(Path(tmp), out_dir, cfg.site, epoch)
    return fetched


def main(argv: list[str] | None = None, client: ReleaseSource | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aptsource")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("build", help="build the source from the tweaks' releases")
    cmd.add_argument("--config", type=Path, default=Path("source.toml"))
    cmd.add_argument("--out", type=Path, required=True, help="new or empty folder")
    args = parser.parse_args(argv)

    client = client or GitHub(token=os.environ.get("GITHUB_TOKEN") or None)
    try:
        fetched = build(args.config, args.out, client)
    except (config.ConfigError, fetch.FetchError, GitHubError, index.RepoError) as exc:
        print(f"aptsource: {exc}", file=sys.stderr)
        return 1
    for f in fetched:
        print(f"aptsource: {f.tweak.package} {f.tag} ({f.path.name})")
    print(f"aptsource: {len(fetched)} package(s) -> {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
