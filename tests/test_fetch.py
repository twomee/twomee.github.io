from dataclasses import replace

import pytest

from aptsource import fetch
from aptsource.fetch import FetchError
from helpers import TWEAK, FakeGitHub, asset_for, control, deb_bytes, release

REPO = TWEAK.repo
NAME = "com.example.tiny_1.0.0_iphoneos-arm64.deb"


def test_choose_release_takes_the_newest_published_by_date_not_list_order():
    old = release("v1", published_at="2026-01-01T00:00:00Z")
    new = release("v2", published_at="2026-06-01T00:00:00Z")
    assert fetch.choose_release(REPO, [old, new], prereleases=False).tag == "v2"


def test_choose_release_skips_drafts_and_prereleases_unless_allowed():
    stable = release("v1", published_at="2026-01-01T00:00:00Z")
    beta = release("v2-beta", published_at="2026-06-01T00:00:00Z", prerelease=True)
    draft = release("v3", published_at="", draft=True)
    releases = [stable, beta, draft]
    assert fetch.choose_release(REPO, releases, prereleases=False).tag == "v1"
    assert fetch.choose_release(REPO, releases, prereleases=True).tag == "v2-beta"


@pytest.mark.parametrize(
    ("releases", "prereleases", "message"),
    [
        ([], True, "no published release"),
        ([release("b", prerelease=True)], False, "not a pre-release"),
        ([release("v1", published_at="yesterday")], False, "bad published_at"),
    ],
)
def test_choose_release_fails_without_a_usable_release(releases, prereleases, message):
    with pytest.raises(FetchError, match=message):
        fetch.choose_release(REPO, releases, prereleases)


def test_choose_asset_takes_the_one_deb_among_other_files():
    deb = asset_for(REPO, "v1", NAME, b"x")
    notes = asset_for(REPO, "v1", "notes.txt", b"y")
    assert fetch.choose_asset(REPO, release("v1", (notes, deb))) == deb


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda a: (), "found 0"),
        (lambda a: (a, replace(a, name="b.deb")), "found 2"),
        (lambda a: (replace(a, name="bad name.deb"),), "unsafe asset name"),
        (
            lambda a: (replace(a, url=a.url.replace("example/tiny", "evil/tiny")),),
            "not served from",
        ),
        (lambda a: (replace(a, url="https://evil.example/" + NAME),), "not served from"),
        (lambda a: (replace(a, digest=""),), "no sha256 digest"),
        (lambda a: (replace(a, digest="md5:abc"),), "no sha256 digest"),
    ],
)
def test_choose_asset_rejects(change, message):
    asset = asset_for(REPO, "v1", NAME, b"x")
    with pytest.raises(FetchError, match=message):
        fetch.choose_asset(REPO, release("v1", change(asset)))


def test_fetch_downloads_verifies_and_writes_the_deb(tmp_path):
    gh = FakeGitHub()
    data = deb_bytes(control())
    gh.publish(REPO, "v1.0.0", data, NAME, published_at="2026-12-15T00:00:00Z")
    got = fetch.fetch(TWEAK, gh, tmp_path)
    assert got.tag == "v1.0.0"
    assert got.path == tmp_path / NAME
    assert got.path.read_bytes() == data
    assert got.published == 1797292800


def test_fetch_rejects_bytes_that_do_not_match_the_digest(tmp_path):
    gh = FakeGitHub()
    rel = gh.publish(REPO, "v1", deb_bytes(control()), NAME)
    gh.blobs[rel.assets[0].url] = b"tampered"
    with pytest.raises(FetchError, match="sha256"):
        fetch.fetch(TWEAK, gh, tmp_path)


def test_fetch_rejects_a_deb_for_another_package(tmp_path):
    gh = FakeGitHub()
    gh.publish(REPO, "v1", deb_bytes(control(package="com.example.other")), NAME)
    with pytest.raises(FetchError, match="is package 'com.example.other'"):
        fetch.fetch(TWEAK, gh, tmp_path)


def test_fetch_rejects_a_file_that_is_not_a_deb(tmp_path):
    gh = FakeGitHub()
    gh.publish(REPO, "v1", b"not an ar archive", NAME)
    with pytest.raises(FetchError, match=REPO):
        fetch.fetch(TWEAK, gh, tmp_path)


def test_fetch_all_fetches_every_tweak_and_refuses_a_shared_file_name(tmp_path):
    gh = FakeGitHub()
    other = replace(TWEAK, repo="example/other", package="com.example.other")
    gh.publish(REPO, "v1", deb_bytes(control()), NAME)
    gh.publish(other.repo, "v1", deb_bytes(control(package=other.package)), "other.deb")
    got = fetch.fetch_all((TWEAK, other), gh, tmp_path)
    assert [f.path.name for f in got] == [NAME, "other.deb"]

    gh.releases_by_repo[other.repo] = []
    gh.publish(other.repo, "v2", deb_bytes(control(package=other.package)), NAME)
    again = tmp_path / "again"
    again.mkdir()
    with pytest.raises(FetchError, match="same file name"):
        fetch.fetch_all((TWEAK, other), gh, again)
