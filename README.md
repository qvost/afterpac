# afterpac

Read `/var/log/pacman.log`, find the last completed `pacman -Syu` transaction, and print upstream release note links for every upgraded package in the curated index.

Read-only, zero third-party dependencies, and no AI-generated summaries. Arch package release suffixes and epochs are stripped before matching upstream version ranges. Missing mappings, missing releases, and later incomplete transactions are printed explicitly as coverage gaps.

## Install

Requires Python 3.10+.

Install with `pipx` or `uv`:

```sh
pipx install git+https://github.com/qvost/afterpac.git
# or
uv tool install git+https://github.com/qvost/afterpac.git
```

Or clone and run the local installer (installs into `~/.local/share/afterpac` and symlinks `~/.local/bin/afterpac`):

```sh
git clone https://github.com/qvost/afterpac.git
cd afterpac
./install.sh
```

Uninstall with `./install.sh --uninstall`.

## Usage

Inspect the last completed upgrade from `/var/log/pacman.log`:

```sh
afterpac
```

Useful flags:
- `--log PATH` reads a different pacman log file.
- `--releases PATH` reads a different release index JSON file.
- `--sources` lists all 30 curated upstream sources without reading `/var/log/pacman.log`.

The checked-in release index (`afterpac_cli/releases.json`) is a snapshot dated 2026-12-28 covering 30 packages and 1,555 release entries.

## Try the offline fixture

```sh
./afterpac --log tests/fixtures/pacman.log --releases tests/fixtures/releases.json
```

## Tests

```sh
python3 -B -m unittest discover -v
```

Tests run completely offline against checked-in fixtures and never modify system packages or configuration.
