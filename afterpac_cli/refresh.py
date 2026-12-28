"""Build a local index on stdout from public upstream listings. Never read the pacman log."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import unescape
from http.client import HTTPException
import json
import re
import sys
from urllib.parse import quote, unquote, urljoin
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .releases import version_key


# Arch package -> upstream repository and its stable release tag prefix.
GITHUB = {
    "alacritty": ("alacritty/alacritty", "v"),
    "bat": ("sharkdp/bat", "v"),
    "btop": ("aristocratos/btop", "v"),
    "cmake": ("Kitware/CMake", "v"),
    "dkms": ("dkms-project/dkms", "v"),
    "fd": ("sharkdp/fd", "v"),
    "fzf": ("junegunn/fzf", "v"),
    "github-cli": ("cli/cli", "v"),
    "gperftools": ("gperftools/gperftools", "gperftools-"),
    "hyprland": ("hyprwm/Hyprland", "v"),
    "jq": ("jqlang/jq", "jq-"),
    "neovim": ("neovim/neovim", "v"),
    "nodejs": ("nodejs/node", "v"),
    "openexr": ("AcademySoftwareFoundation/openexr", "v"),
    "openssl": ("openssl/openssl", "openssl-"),
    "p11-kit": ("p11-glue/p11-kit", ""),
    "podman": ("podman-container-tools/podman", "v"),
    "ripgrep": ("BurntSushi/ripgrep", ""),
    "rust": ("rust-lang/rust", ""),
    "systemd": ("systemd/systemd", "v"),
    "tmux": ("tmux/tmux", ""),
    "zstd": ("meta/zstd", "v"),
}
SOURCES = {
    **{name: f"https://github.com/{repo}/releases" for name, (repo, _) in GITHUB.items()},
    "curl": "https://curl.se/changes.html",
    "firefox": "https://www.mozilla.org/en-US/firefox/releases/",
    "git": "https://github.com/git/git/tree/master/Documentation/RelNotes",
    "go": "https://go.dev/doc/devel/release",
    "linux": "https://www.kernel.org/pub/linux/kernel/",
    "mesa": "https://docs.mesa3d.org/relnotes.html",
    "openssh": "https://www.openssh.com/releasenotes.html",
    "python": "https://docs.python.org/3/whatsnew/changelog.html",
}
GIT_FILES = "https://api.github.com/repos/git/git/contents/Documentation/RelNotes"


def fetch(url: str) -> str:
    request = Request(url, headers={"User-Agent": "afterpac-release-index"})
    with urlopen(request, timeout=15) as response:
        limit = 16 * 1024 * 1024
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("listing too large")
    return body.decode("utf-8", errors="replace")


def github_page(package: str, xml: str) -> tuple[dict[str, str | None], str | None]:
    prefix = GITHUB[package][1]
    entries = {}
    last = None
    for item in ElementTree.fromstring(xml).findall("{*}entry"):
        link = item.find("{*}link")
        url = link.get("href", "") if link is not None else ""
        tag_match = re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/releases/tag/(.+)", url)
        if tag_match is None:
            continue
        last = unquote(tag_match[1])
        version = last.removeprefix(prefix)
        if not last.startswith(prefix) or version_key(package, version) is None:
            continue
        body = item.findtext("{*}content", "")
        plain = " ".join(unescape(re.sub(r"<[^>]+>", " ", body)).split())
        # A bare tag or GitHub's single compare link is not a release note.
        compare_only = re.fullmatch(r"(?:Full Changelog:\s*)?https?://\S+/compare/\S+", plain, re.I)
        entries[version] = url if plain and not compare_only else None
    return entries, last


def listing(package: str, page: str, body: str) -> dict[str, str]:
    if package == "git":
        entries = {}
        for file in json.loads(body):
            match = re.fullmatch(r"([0-9.]+)\.(?:adoc|txt)", file["name"])
            if match and file["html_url"].startswith("https://github.com/git/git/blob/"):
                entries[match[1]] = file["html_url"]
        return entries
    if package == "curl":
        return {v.replace("_", "."): f"{page}#{v}" for v in re.findall(r'<a name="([0-9_]+)"', body)}
    if package == "go":
        return {v: f"{page}#go{v}" for v in re.findall(r'id="go([0-9.]+)"', body)}
    if package == "python":
        return {v.replace("-", "."): f"{page}#python-{v}-final" for v in re.findall(r'id="python-([0-9-]+)-final"', body)}
    paths = {
        "linux": r"ChangeLog-([0-9.]+)",
        "mesa": r"relnotes/([0-9.]+)\.html",
        "firefox": r"/(?:en-US/)?firefox/([0-9.]+)/releasenotes/",
        "openssh": r"txt/release-([0-9.]+p[0-9]+)",
    }
    pattern = r'''href=["'](''' + paths[package] + r''')["']'''
    entries = {version: urljoin(page, link) for link, version in re.findall(pattern, body)}
    if package == "openssh":
        # Portable releases can share a file with OpenBSD. Use only versions named by the link.
        shared = r'''href=["'](txt/release-[0-9.]+)["']\s+id=["']([0-9.]+p[0-9]+)["']'''
        entries.update({version: urljoin(page, link) for link, version in re.findall(shared, body)})
    return entries


def collect(package: str) -> dict:
    source = SOURCES[package]
    releases: dict[str, str | None] = {}
    result = {"source": source, "releases": releases}
    try:
        if package in GITHUB:
            feed = source + ".atom"
            page = feed
            for _ in range(3):
                entries, last = github_page(package, fetch(page))
                releases.update(entries)
                if not last:
                    break
                page = feed + "?after=" + quote(last, safe="")
        else:
            pages = {
                "linux": [source + "v7.x/", source + "v6.x/"],
                "python": [source, "https://docs.python.org/3.14/whatsnew/changelog.html"],
                "git": [GIT_FILES],
            }.get(package, [source])
            for page in pages:
                entries = listing(package, page, fetch(page))
                if not entries:
                    result["issue"] = "An upstream listing contained no recognized releases."
                for label, url in entries.items():
                    if version_key(package, label) is not None:
                        releases[label] = url
    except (OSError, HTTPException, ValueError, ElementTree.ParseError, KeyError, TypeError) as exc:
        result["issue"] = f"An upstream listing could not be read ({type(exc).__name__})."
    if not releases:
        result.setdefault("issue", "No recognized releases in the upstream listing.")
    # Keep the index small even for multi-decade changelog archives.
    latest = sorted(releases, key=lambda label: version_key(package, label), reverse=True)[:150]
    result["releases"] = {label: releases[label] for label in latest}
    return result


def main() -> int:
    packages = sorted(SOURCES)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(zip(packages, pool.map(collect, packages)))
    for package, result in results.items():
        if "issue" in result:
            print(f"{package}: {result['issue']}", file=sys.stderr)
    json.dump({"as_of": date.today().isoformat(), "packages": results}, sys.stdout, indent=2)
    print()
    return int(any("issue" in result for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
