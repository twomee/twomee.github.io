import io
import json
import urllib.error

import pytest

from aptsource import github
from aptsource.github import Asset, GitHub, GitHubError

RELEASES = [
    {
        "tag_name": "v1.0.0",
        "draft": False,
        "prerelease": True,
        "published_at": "2026-12-15T10:00:00Z",
        "assets": [
            {
                "name": "a.deb",
                "size": 3,
                "digest": "sha256:" + "0" * 64,
                "browser_download_url": "https://github.com/o/r/releases/download/v1.0.0/a.deb",
            }
        ],
    },
    {"tag_name": "v2", "draft": True, "prerelease": False, "published_at": None, "assets": []},
]


class Recorder:
    """A urlopen stand-in that records requests and answers with `body`."""

    def __init__(self, body: bytes = b"", error: Exception | None = None):
        self.body, self.error, self.requests = body, error, []

    def __call__(self, request, timeout):
        self.requests.append((request, timeout))
        if self.error:
            raise self.error
        return io.BytesIO(self.body)


def test_releases_parses_the_api_answer_and_sends_the_token():
    opener = Recorder(json.dumps(RELEASES).encode())
    got = GitHub(token="t0ken", opener=opener).releases("o/r")
    assert [r.tag for r in got] == ["v1.0.0", "v2"]
    first = got[0]
    assert first.prerelease and not first.draft
    assert first.assets[0] == Asset(
        "a.deb", 3, "sha256:" + "0" * 64, RELEASES[0]["assets"][0]["browser_download_url"]
    )
    assert got[1].published_at == ""
    request, timeout = opener.requests[0]
    assert request.full_url == "https://api.github.com/repos/o/r/releases?per_page=30"
    assert request.get_header("Authorization") == "Bearer t0ken"
    assert timeout == github.TIMEOUT_SECONDS


def test_releases_without_a_token_sends_no_authorization():
    opener = Recorder(b"[]")
    assert GitHub(opener=opener).releases("o/r") == []
    assert opener.requests[0][0].get_header("Authorization") is None


@pytest.mark.parametrize("body", [b"not json", b'[{"tag_name": "x"}]', b"[1]"])
def test_releases_rejects_an_unexpected_answer(body):
    with pytest.raises(GitHubError, match="unexpected releases answer"):
        GitHub(opener=Recorder(body)).releases("o/r")


def test_download_never_sends_the_token():
    opener = Recorder(b"deb")
    asset = Asset("a.deb", 3, "", "https://github.com/o/r/releases/download/v1/a.deb")
    assert GitHub(token="t0ken", opener=opener).download(asset) == b"deb"
    assert opener.requests[0][0].get_header("Authorization") is None


def test_download_refuses_an_oversized_asset(monkeypatch):
    monkeypatch.setattr(github, "MAX_ASSET_BYTES", 2)
    big = Asset("a.deb", 3, "", "https://github.com/o/r/releases/download/v1/a.deb")
    with pytest.raises(GitHubError, match="over the limit"):
        GitHub(opener=Recorder(b"deb")).download(big)
    # A server that sends more than the asset's declared size is cut off too.
    lying = Asset("a.deb", 1, "", big.url)
    with pytest.raises(GitHubError, match="over 2 bytes"):
        GitHub(opener=Recorder(b"deb")).download(lying)


def test_network_errors_become_github_errors():
    opener = Recorder(error=urllib.error.URLError("down"))
    with pytest.raises(GitHubError, match="down"):
        GitHub(opener=opener).releases("o/r")


def test_non_https_urls_are_refused_before_any_request():
    opener = Recorder(b"secret")
    asset = Asset("a.deb", 3, "", "file:///etc/passwd")
    with pytest.raises(GitHubError, match="non-https"):
        GitHub(opener=opener).download(asset)
    assert opener.requests == []
