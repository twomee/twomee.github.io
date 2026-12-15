import bz2
import gzip
import hashlib
import io
import lzma
import shutil
import tarfile

import pytest

from aptsource import index
from aptsource.index import RepoError
from helpers import SITE, build_deb, control

EPOCH = 1797292800  # 2026-12-15 00:00:00 UTC


def stanzas(text: str) -> list[dict[str, str]]:
    out = []
    for block in text.strip().split("\n\n"):
        fields: dict[str, str] = {}
        key = ""
        for line in block.splitlines():
            if line.startswith(" "):
                fields[key] += "\n" + line
            else:
                key, _, value = line.partition(": ")
                fields[key] = value
        out.append(fields)
    return out


@pytest.fixture
def debs(tmp_path):
    folder = tmp_path / "debs"
    folder.mkdir()
    return folder


@pytest.fixture
def out(tmp_path):
    return tmp_path / "site"


def test_packages_has_control_fields_depiction_and_hashes(debs, out):
    deb = build_deb(debs, "tiny.deb", control(version="1.0.0~beta1"))
    data = deb.read_bytes()
    assert index.build(debs, out, SITE, EPOCH) == 1
    (s,) = stanzas((out / "Packages").read_text())
    assert s["Package"] == "com.example.tiny"
    assert s["Version"] == "1.0.0~beta1"
    assert s["Description"] == "A tiny synthetic package.\n Its second line."
    assert s["Depiction"] == "https://example.github.io/depictions/com.example.tiny/"
    assert s["Filename"] == "debs/tiny.deb"
    assert s["Size"] == str(len(data))
    assert s["MD5sum"] == hashlib.md5(data, usedforsecurity=False).hexdigest()
    assert s["SHA1"] == hashlib.sha1(data, usedforsecurity=False).hexdigest()
    assert s["SHA256"] == hashlib.sha256(data).hexdigest()
    assert (out / s["Filename"]).read_bytes() == data


def test_release_names_the_site_and_hashes_every_packages_file(debs, out):
    build_deb(debs, "tiny.deb", control())
    index.build(debs, out, SITE, EPOCH)
    raw = (out / "Packages").read_bytes()
    assert gzip.decompress((out / "Packages.gz").read_bytes()) == raw
    assert bz2.decompress((out / "Packages.bz2").read_bytes()) == raw
    assert lzma.decompress((out / "Packages.xz").read_bytes()) == raw
    release = (out / "Release").read_text()
    head = dict(
        line.split(": ", 1) for line in release.splitlines() if ": " in line and line[0] != " "
    )
    assert head["Origin"] == head["Label"] == "example"
    assert head["Description"] == "Example tweaks"
    assert head["Date"] == "Tue, 15 Dec 2026 00:00:00 GMT"
    for name in ("Packages", "Packages.gz", "Packages.bz2", "Packages.xz"):
        blob = (out / name).read_bytes()
        assert f" {hashlib.sha256(blob).hexdigest()} {len(blob)} {name}" in release


def test_the_debs_own_generated_and_depiction_fields_are_replaced(debs, out):
    text = control(
        SHA256="stale",
        md5sum="stale",
        SHA512="stale",
        Depiction="https://elsewhere.example/",
        SileoDepiction="https://elsewhere.example/x.json",
    )
    build_deb(debs, "tiny.deb", text)
    index.build(debs, out, SITE, EPOCH)
    packages = (out / "Packages").read_text()
    assert "stale" not in packages and "elsewhere" not in packages
    keys = [line.split(":")[0].lower() for line in packages.splitlines() if line[:1] != " "]
    for key in ("sha256", "md5sum", "depiction"):
        assert keys.count(key) == 1


def test_several_packages_sorted_by_file_name_each_with_a_page(debs, out):
    build_deb(debs, "b.deb", control(package="com.example.b"))
    build_deb(debs, "a.deb", control(package="com.example.a"))
    (debs / "notes.txt").write_text("not a deb")
    assert index.build(debs, out, SITE, EPOCH) == 2
    got = stanzas((out / "Packages").read_text())
    assert [s["Filename"] for s in got] == ["debs/a.deb", "debs/b.deb"]
    for package in ("com.example.a", "com.example.b"):
        assert (out / "depictions" / package / "index.html").is_file()
        assert f'href="depictions/{package}/"' in (out / "index.html").read_text()


@pytest.mark.parametrize("field", index.REQUIRED_FIELDS)
def test_rejects_a_missing_required_field_and_writes_nothing(debs, out, field):
    build_deb(debs, "broken.deb", control(**{field: None}))
    with pytest.raises(RepoError, match=f"broken.deb.*{field}"):
        index.build(debs, out, SITE, EPOCH)
    assert not out.exists()


@pytest.mark.parametrize(
    ("filename", "text", "message"),
    [
        ("bad name.deb", control(), "unsafe file name"),
        ("tiny.deb", control(Architecture="iphoneos-arm"), "not iphoneos-arm64"),
        ("tiny.deb", control(package="../../evil"), "bad Package name"),
    ],
)
def test_rejects_a_bad_deb(debs, out, filename, text, message):
    build_deb(debs, filename, text)
    with pytest.raises(RepoError, match=message):
        index.build(debs, out, SITE, EPOCH)


def test_rejects_the_same_package_twice(debs, out):
    build_deb(debs, "a.deb", control(version="1.0"))
    build_deb(debs, "b.deb", control(version="2.0"))
    with pytest.raises(RepoError, match="in two .debs"):
        index.build(debs, out, SITE, EPOCH)


def test_rejects_bad_folders(debs, out, tmp_path):
    with pytest.raises(RepoError, match="not a folder"):
        index.build(tmp_path / "nope", out, SITE, EPOCH)
    with pytest.raises(RepoError, match="no .deb"):
        index.build(debs, out, SITE, EPOCH)
    build_deb(debs, "tiny.deb", control())
    out.mkdir()
    (out / "old").write_text("x")
    with pytest.raises(RepoError, match="absent or empty"):
        index.build(debs, out, SITE, EPOCH)


def test_output_is_deterministic(debs, tmp_path):
    build_deb(debs, "tiny.deb", control())
    first, second = tmp_path / "one", tmp_path / "two"
    index.build(debs, first, SITE, EPOCH)
    index.build(debs, second, SITE, EPOCH)
    for path in first.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (second / path.relative_to(first)).read_bytes()


def test_pages_escape_control_text_and_hide_email_addresses(debs, out):
    text = control(
        Name="<script>alert(1)</script> & more",
        Homepage="https://example.com/tiny",
    )
    build_deb(debs, "tiny.deb", text)
    index.build(debs, out, SITE, EPOCH)
    page = (out / "depictions" / "com.example.tiny" / "index.html").read_text()
    home = (out / "index.html").read_text()
    for html in (page, home):
        assert "<script>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in html
        assert "@" not in html
    assert 'href="https://example.com/tiny"' in page
    assert "sileo://source/https://example.github.io/" in home


def test_a_non_https_homepage_is_not_linked(debs, out):
    build_deb(debs, "tiny.deb", control(Homepage="javascript:alert(1)"))
    index.build(debs, out, SITE, EPOCH)
    page = (out / "depictions" / "com.example.tiny" / "index.html").read_text()
    assert "javascript:" not in page


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (" leading continuation\n", "continuation"),
        ("Package: a\nPackage: b\n", "duplicate field"),
        ("Package: a\n\nVersion: 1\n", "more than one paragraph"),
        ("no colon here\n", "bad control line"),
    ],
)
def test_parse_control_rejects_malformed_text(text, message):
    with pytest.raises(RepoError, match=message):
        index.parse_control(text)


def test_pure_reader_handles_gnu_and_bsd_member_names(tmp_path):
    deb = build_deb(tmp_path, "tiny.deb", control())
    members = dict(index._ar_members(deb.read_bytes(), deb.name))
    assert set(members) >= {"debian-binary", "control.tar.gz", "data.tar.gz"}

    def ar(name_field: bytes, data: bytes) -> bytes:
        header = name_field.ljust(16) + b"0".ljust(12) + b"0".ljust(6) * 2
        header += b"100644".ljust(8) + str(len(data)).encode().ljust(10) + b"`\n"
        return header + data + (b"\n" if len(data) % 2 else b"")

    ctrl = members["control.tar.gz"]
    gnu = index.AR_MAGIC + ar(b"control.tar.gz/", ctrl)
    bsd = index.AR_MAGIC + ar(b"#1/14", b"control.tar.gz" + ctrl)
    for blob in (gnu, bsd):
        path = tmp_path / "x.deb"
        path.write_bytes(blob)
        assert "Package: com.example.tiny" in index.read_control_pure(path)


def _member(size: bytes, data: bytes = b"") -> bytes:
    return index.AR_MAGIC + b"debian-binary".ljust(48) + size.ljust(10) + b"`\n" + data


@pytest.mark.parametrize(
    ("blob", "message"),
    [
        (b"not an ar archive", "no ar header"),
        (index.AR_MAGIC + b"short", "truncated or corrupt"),
        (_member(b"abc"), "member size"),
        (_member(b"99", b"x"), "truncated ar member"),
        (_member(b"0"), "no control.tar"),
    ],
)
def test_pure_reader_rejects_broken_archives(tmp_path, blob, message):
    path = tmp_path / "x.deb"
    path.write_bytes(blob)
    with pytest.raises(RepoError, match=message):
        index.read_control_pure(path)


def _ar_with_control_tar(tar_bytes: bytes) -> bytes:
    size = str(len(tar_bytes)).encode()
    header = b"control.tar.gz/".ljust(48) + size.ljust(10) + b"`\n"
    return index.AR_MAGIC + header + tar_bytes + (b"\n" if len(tar_bytes) % 2 else b"")


def _tar_gz(name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo(name)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.mark.parametrize(
    ("tar_bytes", "message"),
    [
        (b"garbage", "unreadable"),
        (_tar_gz("./other", b"x"), "has no control file"),
        (_tar_gz("./control", b"\xff\xfe"), "not UTF-8"),
    ],
)
def test_pure_reader_rejects_a_bad_control_tar(tmp_path, tar_bytes, message):
    path = tmp_path / "x.deb"
    path.write_bytes(_ar_with_control_tar(tar_bytes))
    with pytest.raises(RepoError, match=message):
        index.read_control_pure(path)


def test_pure_reader_rejects_an_oversized_control(tmp_path, monkeypatch):
    monkeypatch.setattr(index, "MAX_CONTROL_BYTES", 4)
    path = tmp_path / "x.deb"
    path.write_bytes(_ar_with_control_tar(_tar_gz("./control", b"Package: x\n")))
    with pytest.raises(RepoError, match="too large"):
        index.read_control_pure(path)


@pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="needs dpkg-deb")
def test_dpkg_and_pure_readers_agree(tmp_path):
    deb = build_deb(tmp_path, "tiny.deb", control())
    assert index.parse_control(index.read_control_dpkg(deb)) == index.parse_control(
        index.read_control_pure(deb)
    )
    broken = tmp_path / "broken.deb"
    broken.write_bytes(b"nope")
    with pytest.raises(RepoError, match="dpkg-deb"):
        index.read_control_dpkg(broken)


def test_pages_use_the_source_icon_and_https_package_icons_only(debs, out):
    build_deb(debs, "a.deb", control(package="com.example.a", Icon="https://example.com/a.png"))
    build_deb(debs, "b.deb", control(package="com.example.b", Icon="file:///Applications/b.png"))
    index.build(debs, out, SITE, EPOCH)
    home = (out / "index.html").read_text()
    page_a = (out / "depictions" / "com.example.a" / "index.html").read_text()
    page_b = (out / "depictions" / "com.example.b" / "index.html").read_text()
    for html in (home, page_a, page_b):
        assert '<link rel="icon" href="https://example.github.io/CydiaIcon.png">' in html
    assert '<img class="icon" src="CydiaIcon.png"' in home
    assert 'src="https://example.com/a.png"' in home and 'src="https://example.com/a.png"' in page_a
    assert "file://" not in home and "file://" not in page_b
    # The Icon field itself reaches Packages unchanged: it is the tweak's data.
    assert "Icon: file:///Applications/b.png" in (out / "Packages").read_text()
