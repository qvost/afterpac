"""Load the local index and match published notes to upstream version ranges."""

from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .log import Change


Version = tuple[tuple[int, ...], int]
NUMBER = r"[0-9]{1,8}"
DOT_VERSION = rf"{NUMBER}(?:\.{NUMBER}){{1,4}}"
PKGREL = rf"{NUMBER}(?:\.{NUMBER})*"


def version_key(package: str, version: str) -> Version | None:
    suffix = 0
    if package == "tmux":
        match = re.fullmatch(rf"({DOT_VERSION})(?:[._]?([a-z]))?", version)
        if not match:
            return None
        version, letter = match.groups()
        suffix = ord(letter) - ord("a") + 1 if letter else 0
    elif package == "openssh":
        match = re.fullmatch(rf"({NUMBER}\.{NUMBER})p({NUMBER})", version)
        if not match:
            return None
        version, patch = match.groups()
        suffix = int(patch)
    elif package == "linux":
        match = re.fullmatch(rf"({NUMBER}\.{NUMBER}(?:\.{NUMBER})?)(?:\.arch{NUMBER})?", version)
        if not match:
            return None
        parts = tuple(map(int, match[1].split(".")))
        return (parts if len(parts) == 3 else (*parts, 0)), 0
    elif not re.fullmatch(rf"{NUMBER}(?:\.{NUMBER}){{0,4}}" if package == "systemd" else DOT_VERSION, version):
        return None
    return tuple(map(int, version.split("."))), suffix


def arch_key(package: str, raw: str) -> Version | None:
    epoch, sep, remainder = raw.partition(":")
    if sep and not re.fullmatch(NUMBER, epoch):
        return None
    version, release_sep, pkgrel = (remainder if sep else raw).rpartition("-")
    if not release_sep or not re.fullmatch(PKGREL, pkgrel):
        return None
    return version_key(package, version)


@dataclass(frozen=True)
class Release:
    version: str
    key: Version
    url: str | None


@dataclass(frozen=True)
class Source:
    url: str
    releases: tuple[Release, ...]
    issue: str | None = None


@dataclass(frozen=True)
class Index:
    as_of: date
    packages: dict[str, Source]


def https_url(value: object) -> str:
    if isinstance(value, str) and value.isascii() and value.isprintable() and not any(c.isspace() for c in value):
        parts = urlsplit(value)
        if parts.scheme == "https" and parts.hostname and parts.username is None and "\\" not in value:
            return value
    raise ValueError("expected an HTTPS source URL")


def load_index(path: Path) -> Index:
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or not isinstance(data.get("as_of"), str) or not isinstance(data.get("packages"), dict):
        raise ValueError("expected an index date and package map")
    packages = {}
    for package, entry in data["packages"].items():
        if not re.fullmatch(r"[a-z0-9@.+-]+", package) or not isinstance(entry, dict):
            raise ValueError("invalid package record")
        releases = entry.get("releases")
        issue = entry.get("issue")
        if not isinstance(releases, dict) or (issue is not None and (not isinstance(issue, str) or not issue.isprintable())):
            raise ValueError(f"invalid release data for {package}")
        by_version: dict[Version, Release] = {}
        for label, url in releases.items():
            key = version_key(package, label)
            if key is None:
                raise ValueError(f"invalid upstream version for {package}")
            release = Release(label, key, None if url is None else https_url(url))
            previous = by_version.get(key)
            if previous is None or (release.url and not previous.url):
                by_version[key] = release
        packages[package] = Source(
            https_url(entry.get("source")),
            tuple(sorted(by_version.values(), key=lambda release: release.key)),
            issue,
        )
    return Index(date.fromisoformat(data["as_of"]), packages)


@dataclass(frozen=True)
class Coverage:
    matches: tuple[Release, ...] = ()
    gaps: tuple[str, ...] = ()
    explanation: str | None = None


def match_notes(change: Change, source: Source | None) -> Coverage:
    if change.old is None:
        return Coverage(explanation="New install has no previous version to compare.")
    if change.new is None:
        return Coverage(explanation="Removed package has no new version to compare.")
    if change.old == change.new:
        return Coverage(explanation="Version unchanged.")
    if source is None:
        return Coverage(gaps=("No curated upstream source for this package.",))
    old = arch_key(change.package, change.old)
    new = arch_key(change.package, change.new)
    if old is None or new is None:
        return Coverage(gaps=("Could not map both Arch versions to upstream releases.",))
    if old == new:
        return Coverage(explanation="Upstream version unchanged.")
    if change.action == "downgraded" or new < old:
        return Coverage(explanation="No forward upstream version range.")

    gaps = [source.issue] if source.issue else []
    if not source.releases:
        return Coverage(gaps=tuple(gaps) or ("No release entries in the index.",))
    selected = tuple(entry for entry in source.releases if old < entry.key <= new)
    if not any(entry.key == old for entry in source.releases):
        gaps.append("The previous upstream version is missing from the index.")
    if not any(entry.key == new for entry in selected):
        gaps.append("The new upstream version is missing from the index.")
    without_notes = [entry.version for entry in selected if entry.url is None]
    if without_notes:
        gaps.append(f"No release notes indexed for {', '.join(without_notes)}.")
    return Coverage(tuple(entry for entry in selected if entry.url), tuple(gaps))
