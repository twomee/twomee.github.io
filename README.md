# twomee's tweak source

A Sileo / Zebra package source for rootless jailbreaks:

```
https://twomee.github.io/
```

In Sileo: **Sources → + →** paste the address → **Add Source**. Or open
[the source's page](https://twomee.github.io/) on the device and tap
**Add to Sileo** / **Add to Zebra**.

| Package | Project |
|---|---|
| Timbre EQ (`com.timbreeq.tweak`) | [twomee/Timbre](https://github.com/twomee/Timbre) |

## How it works

This repo holds no packages. [`source.toml`](source.toml) lists the tweaks;
the [publish workflow](.github/workflows/publish.yml) collects the newest
GitHub Release of each one, checks it, builds the APT index and deploys it to
GitHub Pages. It runs every 6 hours, on every push here, and on demand:

```bash
gh workflow run publish -R twomee/twomee.github.io
```

A tweak's .deb is published only when:

- it is the release's single `.deb` asset, served from that tweak's own repo;
- its SHA-256 matches the digest GitHub recorded at upload;
- its control file's `Package` is the one `source.toml` names for that repo.

If any check fails, nothing is deployed and the live source stays as it was.
Tweak repos need no token and no knowledge of this repo: they only publish
Releases. Each package's page in Sileo (its Depiction) is generated here.

Pre-releases are published only for tweaks with `prereleases = true`. Only the
newest release of each tweak is listed.

## Adding a tweak

1. In the tweak's repo, attach the `.deb` to a GitHub Release (one `.deb` per
   release; `Architecture: iphoneos-arm64`).
2. Add a `[[tweak]]` table to `source.toml` with its `repo` and `package`.
3. Open a pull request. CI builds the source against the real releases, so a
   tweak that would fail to publish fails the PR.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit install
.venv/bin/python -m pytest                              # tests, coverage >= 90%
.venv/bin/python -m aptsource build --out _site         # a real build, locally
```

The build itself uses only the Python standard library (3.12+).

## License

[MIT](LICENSE). Each package keeps its own project's license.
