"""The whole build, source.toml to site, against a fake GitHub."""

import pytest

from aptsource import cli
from helpers import FakeGitHub, control, deb_bytes

CONFIG = """\
[site]
url = "https://example.github.io/"
label = "example"
description = "Example tweaks"

[[tweak]]
repo = "example/one"
package = "com.example.one"
prereleases = true

[[tweak]]
repo = "example/two"
package = "com.example.two"

[[tweak]]
repo = "example/off"
package = "com.example.off"
enabled = false
"""


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "source.toml"
    path.write_text(CONFIG)
    return path


@pytest.fixture
def gh():
    fake = FakeGitHub()
    fake.publish(
        "example/one",
        "v1.0.0-beta1",
        deb_bytes(control(package="com.example.one", version="1.0.0~beta1")),
        "one.deb",
        prerelease=True,
        published_at="2026-12-15T00:00:00Z",
    )
    fake.publish(
        "example/two",
        "v2.0.0",
        deb_bytes(control(package="com.example.two", version="2.0.0")),
        "two.deb",
        published_at="2026-12-01T00:00:00Z",
    )
    return fake


def test_build_publishes_every_enabled_tweak_dated_by_the_newest_release(
    config, gh, tmp_path, capsys
):
    out = tmp_path / "site"
    assert cli.main(["build", "--config", str(config), "--out", str(out)], client=gh) == 0
    packages = (out / "Packages").read_text()
    assert "Package: com.example.one" in packages
    assert "Package: com.example.two" in packages
    assert "com.example.off" not in packages
    assert "Date: Tue, 15 Dec 2026 00:00:00 GMT" in (out / "Release").read_text()
    printed = capsys.readouterr().out
    assert "com.example.one v1.0.0-beta1 (one.deb)" in printed
    assert "2 package(s)" in printed


def test_a_failing_tweak_fails_the_whole_build_and_writes_nothing(config, gh, tmp_path, capsys):
    gh.releases_by_repo["example/two"] = []
    out = tmp_path / "site"
    assert cli.main(["build", "--config", str(config), "--out", str(out)], client=gh) == 1
    assert "example/two: no published release" in capsys.readouterr().err
    assert not out.exists()


def test_a_bad_config_is_reported(tmp_path, capsys):
    bad = tmp_path / "source.toml"
    bad.write_text("[site]\n")
    assert (
        cli.main(["build", "--config", str(bad), "--out", str(tmp_path / "o")], client=FakeGitHub())
        == 1
    )
    assert "aptsource: source.toml" in capsys.readouterr().err


def test_main_uses_the_real_client_with_the_token_from_the_environment(
    monkeypatch, config, tmp_path
):
    made = {}

    class Spy(FakeGitHub):
        def __init__(self, token=None):
            super().__init__()
            made["token"] = token

    monkeypatch.setattr(cli, "GitHub", Spy)
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    assert cli.main(["build", "--config", str(config), "--out", str(tmp_path / "o")]) == 1
    assert made["token"] == "t0ken"
