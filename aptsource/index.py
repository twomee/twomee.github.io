"""Turns a folder of .debs into a Sileo/Zebra/Cydia (APT) repo.

build(debs_dir, out_dir, site, epoch) writes, into an absent or empty out_dir:

    debs/<file>.deb              each .deb, copied byte for byte
    Packages                     one stanza per .deb: its control fields, a
                                 Depiction on this site, then Filename, Size,
                                 MD5sum, SHA1 and SHA256 of the file
    Packages.gz/.bz2/.xz
    Release                      the site's label and description, and the
                                 size and hashes of every Packages file
    index.html                   the source's page: how to add it, and a list
                                 of its packages
    depictions/<package>/index.html   one package's page

Every .deb is checked before anything is written. The output is
deterministic: the same .debs and epoch give the same bytes.

Control data is read with `dpkg-deb -f` when it is installed, otherwise by a
pure-Python ar + tar reader (stdlib only, so tests run anywhere).
"""

from __future__ import annotations

import bz2
import email.utils
import gzip
import hashlib
import html
import io
import lzma
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

from aptsource.config import PACKAGE, Site

REQUIRED_FIELDS = ("Package", "Version", "Architecture", "Maintainer", "Description")
ARCHITECTURES = ("iphoneos-arm64", "all")
# Written here; a control file's own copies are dropped. APT field names are
# case-insensitive. SHA512 is dropped too, since a stale hash beside the real
# ones would fail the download, and the deb's own depiction fields give way to
# this site's page.
GENERATED_FIELDS = ("Depiction", "Filename", "Size", "MD5sum", "SHA1", "SHA256")
DROPPED_FIELDS = {f.lower() for f in GENERATED_FIELDS} | {"sha512", "sileodepiction"}
HASHES = (("MD5Sum", "md5"), ("SHA1", "sha1"), ("SHA256", "sha256"))

# A file name goes into Packages and a URL as is: no spaces, no newlines.
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~-]*\.deb")
FIELD_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
MAX_CONTROL_BYTES = 1024 * 1024
# The source's own icon: Sileo and Zebra fetch this name from the source root.
# The build copies it there from static/ (see cli.py); the pages use it too.
SOURCE_ICON = "CydiaIcon.png"
AR_MAGIC = b"!<arch>\n"


class RepoError(Exception):
    """A .deb or the input cannot make a valid repo."""


def read_control_dpkg(deb: Path) -> str:
    """The control fields of `deb`, as printed by `dpkg-deb -f`."""
    proc = subprocess.run(["dpkg-deb", "-f", str(deb)], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RepoError(f"{deb.name}: dpkg-deb: {proc.stderr.strip()}")
    return proc.stdout


def _ar_members(blob: bytes, name: str):
    """Yields (member name, data) of an ar archive, GNU or BSD names."""
    if not blob.startswith(AR_MAGIC):
        raise RepoError(f"{name}: not a .deb (no ar header)")
    pos = len(AR_MAGIC)
    while pos < len(blob):
        header = blob[pos : pos + 60]
        if len(header) < 60 or header[58:60] != b"`\n":
            raise RepoError(f"{name}: truncated or corrupt ar archive")
        try:
            size = int(header[48:58].decode("ascii"))
        except ValueError as exc:
            raise RepoError(f"{name}: corrupt ar member size") from exc
        data = blob[pos + 60 : pos + 60 + size]
        if len(data) < size:
            raise RepoError(f"{name}: truncated ar member")
        member = header[:16].decode("ascii", "replace").rstrip(" ")
        if member.startswith("#1/"):  # BSD: the name leads the data
            length = int(member[3:])
            member = data[:length].decode("utf-8", "replace").rstrip("\0")
            data = data[length:]
        else:
            member = member.rstrip("/")  # GNU ends names with "/"
        yield member, data
        pos += 60 + size + (size % 2)


def read_control_pure(deb: Path) -> str:
    """The control file of `deb`, read with the stdlib only."""
    for member, data in _ar_members(deb.read_bytes(), deb.name):
        if not member.startswith("control.tar"):
            continue
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
                for info in tar.getmembers():
                    if info.name in ("./control", "control") and info.isfile():
                        if info.size > MAX_CONTROL_BYTES:
                            raise RepoError(f"{deb.name}: control file too large")
                        return tar.extractfile(info).read().decode("utf-8")
        except (tarfile.TarError, EOFError, OSError, lzma.LZMAError) as exc:
            raise RepoError(f"{deb.name}: unreadable {member}: {exc}") from exc
        except UnicodeDecodeError as exc:
            raise RepoError(f"{deb.name}: control file is not UTF-8") from exc
        raise RepoError(f"{deb.name}: {member} has no control file")
    raise RepoError(f"{deb.name}: no control.tar member")


def read_control(deb: Path) -> str:
    if shutil.which("dpkg-deb"):
        return read_control_dpkg(deb)
    return read_control_pure(deb)


def parse_control(text: str, name: str = "control") -> list[tuple[str, str]]:
    """Ordered (field, value) pairs of one control paragraph.

    A continuation line is kept in the value as "\\n" plus the line, leading
    space included, so `f"{field}: {value}"` writes it back unchanged.
    """
    fields: list[tuple[str, str]] = []
    seen: set[str] = set()
    ended = False
    for line in text.splitlines():
        if not line.strip():
            ended = bool(fields)
            continue
        if ended:
            raise RepoError(f"{name}: control has more than one paragraph")
        if line[0] in " \t":
            if not fields:
                raise RepoError(f"{name}: control starts with a continuation line")
            key, value = fields[-1]
            fields[-1] = (key, value + "\n" + line.rstrip())
            continue
        key, sep, value = line.partition(":")
        if not sep or not FIELD_NAME.fullmatch(key):
            raise RepoError(f"{name}: bad control line {line!r}")
        if key.lower() in seen:
            raise RepoError(f"{name}: duplicate field {key}")
        seen.add(key.lower())
        fields.append((key, value.strip()))
    return fields


def package_of(deb: Path) -> str:
    """The Package field of `deb` ("" when it has none)."""
    return dict(parse_control(read_control(deb), deb.name)).get("Package", "")


def depiction_url(site: Site, package: str) -> str:
    return f"{site.url}depictions/{package}/"


def describe(deb: Path, site: Site) -> list[tuple[str, str]]:
    """The Packages stanza of one .deb."""
    if not SAFE_NAME.fullmatch(deb.name):
        raise RepoError(f"{deb.name}: unsafe file name (allowed: {SAFE_NAME.pattern})")
    fields = parse_control(read_control(deb), deb.name)
    values = dict(fields)
    missing = [f for f in REQUIRED_FIELDS if not values.get(f)]
    if missing:
        raise RepoError(f"{deb.name}: control is missing {', '.join(missing)}")
    if not PACKAGE.fullmatch(values["Package"]):
        raise RepoError(f"{deb.name}: bad Package name {values['Package']!r}")
    if values["Architecture"] not in ARCHITECTURES:
        raise RepoError(f"{deb.name}: Architecture {values['Architecture']} is not iphoneos-arm64")
    data = deb.read_bytes()
    stanza = [(k, v) for k, v in fields if k.lower() not in DROPPED_FIELDS]
    stanza += [
        ("Depiction", depiction_url(site, values["Package"])),
        ("Filename", f"debs/{deb.name}"),
        ("Size", str(len(data))),
        # APT requires MD5sum and SHA1; integrity rests on SHA256.
        ("MD5sum", hashlib.md5(data, usedforsecurity=False).hexdigest()),
        ("SHA1", hashlib.sha1(data, usedforsecurity=False).hexdigest()),
        ("SHA256", hashlib.sha256(data).hexdigest()),
    ]
    return stanza


def render_stanza(fields: list[tuple[str, str]]) -> str:
    return "".join(f"{k}: {v}\n" for k, v in fields)


def compressed(packages: bytes) -> dict[str, bytes]:
    """Packages and its compressed copies; mtime 0 keeps gzip reproducible."""
    return {
        "Packages": packages,
        "Packages.gz": gzip.compress(packages, compresslevel=9, mtime=0),
        "Packages.bz2": bz2.compress(packages, 9),
        "Packages.xz": lzma.compress(packages, preset=9),
    }


def render_release(site: Site, files: dict[str, bytes], epoch: int) -> str:
    lines = [
        f"Origin: {site.label}",
        f"Label: {site.label}",
        "Suite: stable",
        "Version: 1.0",
        "Codename: ios",
        "Architectures: iphoneos-arm64",
        "Components: main",
        f"Description: {site.description}",
        f"Date: {email.utils.formatdate(epoch, usegmt=True)}",
    ]
    for section, algo in HASHES:
        lines.append(f"{section}:")
        for name in sorted(files):
            blob = files[name]
            lines.append(
                f" {hashlib.new(algo, blob, usedforsecurity=False).hexdigest()} {len(blob)} {name}"
            )
    return "\n".join(lines) + "\n"


def _description_html(value: str) -> str:
    """A Debian Description: first line is the summary, " ." a blank line."""
    lines = ["" if line.strip() == "." else line.strip() for line in value.split("\n")]
    return "".join(f"<p>{html.escape(p)}</p>" for p in lines if p)


def _person(value: str) -> str:
    """The name part of "name <email>": the pages show no address."""
    return value.split("<", 1)[0].strip()


STYLE = """
body { background: #0b0d12; color: #e8eaf0; font: 16px/1.5 -apple-system, sans-serif;
  margin: 0 auto; max-width: 40rem; padding: 1.5rem; }
a { color: #22e4f0; }
code { background: #161a23; padding: .1rem .3rem; border-radius: 4px; }
.add { display: inline-block; background: #2f6bff; color: #fff; padding: .5rem 1rem;
  border-radius: 8px; text-decoration: none; margin: .25rem .5rem .25rem 0; }
section { border-top: 1px solid #222838; margin-top: 1.5rem; }
th { text-align: left; padding-right: 1rem; color: #9aa3b5; font-weight: normal; }
.icon { width: 64px; height: 64px; border-radius: 14px; vertical-align: middle;
  margin-right: .75rem; }
.small { width: 40px; height: 40px; border-radius: 9px; }
"""


def _page(site: Site, title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<link rel="icon" href="{html.escape(site.url + SOURCE_ICON)}">
<link rel="apple-touch-icon" href="{html.escape(site.url + SOURCE_ICON)}">
<style>{STYLE}</style>
</head>
<body>
{body}
</body>
</html>
"""


def _icon(values: dict[str, str], css: str) -> str:
    """The package's own icon (its control's Icon field), if it is an https URL."""
    url = values.get("Icon", "")
    if not url.startswith("https://"):
        return ""
    return f'<img class="{css}" src="{html.escape(url)}" alt="">'


def _title(values: dict[str, str]) -> str:
    return values.get("Name") or values["Package"]


def render_index(site: Site, stanzas: list[list[tuple[str, str]]]) -> str:
    url = html.escape(site.url)
    items = []
    for stanza in stanzas:
        v = dict(stanza)
        summary = v["Description"].split("\n", 1)[0]
        items.append(
            f'<section><h2><a href="depictions/{html.escape(v["Package"])}/">'
            f"{_icon(v, 'icon small')}{html.escape(_title(v))}</a></h2>"
            f"<p>{html.escape(summary)}</p>"
            f"<p>Version {html.escape(v['Version'])}</p></section>"
        )
    body = (
        f'<h1><img class="icon" src="{html.escape(SOURCE_ICON)}" alt="">'
        f"{html.escape(site.label)}</h1>"
        f"<p>{html.escape(site.description)}</p>"
        f"<p>Add this source to your package manager: <code>{url}</code></p>"
        f'<p><a class="add" href="sileo://source/{url}">Add to Sileo</a>'
        f'<a class="add" href="zbra://sources/add/{url}">Add to Zebra</a></p>' + "".join(items)
    )
    return _page(site, site.label, body)


def render_depiction(site: Site, stanza: list[tuple[str, str]]) -> str:
    v = dict(stanza)
    rows = [
        ("Version", v["Version"]),
        ("Package", v["Package"]),
        ("Section", v.get("Section", "")),
        ("Requires", v.get("Depends", "")),
        ("Author", _person(v.get("Author") or v["Maintainer"])),
    ]
    table = "".join(
        f"<tr><th>{html.escape(k)}</th><td>{html.escape(val)}</td></tr>" for k, val in rows if val
    )
    homepage = v.get("Homepage", "")
    link = (
        f'<p><a href="{html.escape(homepage)}">Project page</a></p>'
        if homepage.startswith("https://")
        else ""
    )
    body = (
        f"<h1>{_icon(v, 'icon')}{html.escape(_title(v))}</h1>"
        f"{_description_html(v['Description'])}"
        f"<table>{table}</table>{link}"
        f'<p><a href="{html.escape(site.url)}">All packages from {html.escape(site.label)}</a></p>'
    )
    return _page(site, _title(v), body)


def build(debs_dir: Path, out_dir: Path, site: Site, epoch: int) -> int:
    """Writes the repo; returns the number of packages."""
    if not debs_dir.is_dir():
        raise RepoError(f"{debs_dir}: not a folder")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise RepoError(f"{out_dir}: must be absent or empty")
    debs = sorted(p for p in debs_dir.iterdir() if p.suffix == ".deb" and p.is_file())
    if not debs:
        raise RepoError(f"{debs_dir}: no .deb files")

    # Check everything before writing anything.
    stanzas = [describe(deb, site) for deb in debs]
    seen: set[str] = set()
    for stanza in stanzas:
        package = dict(stanza)["Package"]
        if package in seen:
            raise RepoError(f"{package} is in two .debs")
        seen.add(package)
    packages = "\n".join(render_stanza(s) for s in stanzas).encode("utf-8")
    files = compressed(packages)

    (out_dir / "debs").mkdir(parents=True, exist_ok=True)
    for deb in debs:
        shutil.copyfile(deb, out_dir / "debs" / deb.name)
    for name, blob in files.items():
        (out_dir / name).write_bytes(blob)
    (out_dir / "Release").write_text(render_release(site, files, epoch), encoding="utf-8")
    (out_dir / "index.html").write_text(render_index(site, stanzas), encoding="utf-8")
    for stanza in stanzas:
        page = out_dir / "depictions" / dict(stanza)["Package"] / "index.html"
        page.parent.mkdir(parents=True)
        page.write_text(render_depiction(site, stanza), encoding="utf-8")
    return len(stanzas)
