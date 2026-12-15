"""Builds the twomee Sileo/Zebra source from the tweaks' GitHub Releases.

config  reads source.toml (the site and its tweaks)
github  reads releases and downloads assets from the GitHub API
fetch   picks each tweak's release and .deb, and verifies what it downloads
index   turns a folder of .debs into an APT repo (Packages, Release, pages)
cli     python -m aptsource build: the four above, in order
"""
