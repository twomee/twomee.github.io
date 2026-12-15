from pathlib import Path

import pytest

from aptsource import config
from aptsource.config import ConfigError

ROOT = Path(__file__).resolve().parent.parent


def valid() -> dict:
    return {
        "site": {
            "url": "https://example.github.io/",
            "label": "example",
            "description": "Example tweaks",
        },
        "tweak": [
            {"repo": "example/one", "package": "com.example.one", "prereleases": True},
            {"repo": "example/two", "package": "com.example.two", "enabled": False},
        ],
    }


def test_the_committed_source_toml_is_valid():
    cfg = config.load(ROOT / "source.toml")
    assert cfg.site.url == "https://twomee.github.io/"
    assert [t.package for t in cfg.enabled] == ["com.timbreeq.tweak"]


def test_parse_reads_site_tweaks_and_defaults():
    cfg = config.parse(valid())
    assert cfg.site.label == "example"
    one, two = cfg.tweaks
    assert (one.prereleases, one.enabled) == (True, True)
    assert (two.prereleases, two.enabled) == (False, False)
    assert cfg.enabled == (one,)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.pop("site"), "missing site"),
        (lambda d: d.update(extra=1), "unknown key extra"),
        (lambda d: d.update(tweak=[]), "at least one tweak"),
        (lambda d: d["site"].update(url="http://x.io/"), "url must be https"),
        (lambda d: d["site"].update(url="https://x.io"), "end with /"),
        (lambda d: d["site"].update(label=" "), "label must be non-empty"),
        (lambda d: d["site"].update(description="a\nb"), "one line"),
        (lambda d: d["site"].update(description="x" * 201), "one line"),
        (lambda d: d["site"].update(label=3), "label must be non-empty"),
        (lambda d: d["tweak"][0].update(repo="no-slash"), "owner/name"),
        (lambda d: d["tweak"][0].update(repo="a/b/c"), "owner/name"),
        (lambda d: d["tweak"][0].update(package="Com.Upper"), "Debian package"),
        (lambda d: d["tweak"][0].update(package="../x"), "Debian package"),
        (lambda d: d["tweak"][0].update(prerelease=True), "unknown key prerelease"),
        (lambda d: d["tweak"][0].update(enabled="yes"), "true or false"),
        (lambda d: d["tweak"][1].update(package="com.example.one"), "package listed twice"),
        (lambda d: d["tweak"][1].update(repo="Example/One"), "repo listed twice"),
        (lambda d: d["tweak"][0].update(enabled=False), "no tweak is enabled"),
        (lambda d: d.update(tweak=["x"]), "must be a table"),
    ],
)
def test_parse_rejects(mutate, message):
    data = valid()
    mutate(data)
    with pytest.raises(ConfigError, match=message):
        config.parse(data)


def test_load_reports_a_bad_file(tmp_path):
    bad = tmp_path / "source.toml"
    bad.write_text("[site\n")
    with pytest.raises(ConfigError, match="source.toml"):
        config.load(bad)
    with pytest.raises(ConfigError, match="missing.toml"):
        config.load(tmp_path / "missing.toml")
