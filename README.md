# afterpac

Run `afterpac` after `pacman -Syu` to see which packages changed, read upstream release notes, and check whether any services still use deleted code. It reads your pacman log and a bundled release index. It never starts an upgrade, edits a config file, or runs a suggested command.

![afterpac showing a service restart suggestion, a pending config file, a broken link, and six package changes](docs/preview.png)

The preview uses the sample log and simulated system checks. [See the same results in the terminal report](docs/report.png).

## Install

Use Python 3.10 or newer. The dashboard uses the standard library's `curses` module. There are no third-party Python dependencies.

Choose one installer.

```sh
uv tool install git+https://github.com/qvost/afterpac.git
# or
pipx install git+https://github.com/qvost/afterpac.git
```

You can also install from a checkout.

```sh
git clone https://github.com/qvost/afterpac.git
cd afterpac
./install.sh
```

The script copies afterpac to `$XDG_DATA_HOME/afterpac`, which defaults to `~/.local/share/afterpac`. It links the command in `~/.local/bin`. Run `./install.sh --uninstall` to remove that installation.

## Review an upgrade

```sh
afterpac                       # Print the report and exit
afterpac -i                    # Open the dashboard
afterpac --no-checks           # Show only the transaction and release notes
afterpac --sources             # List upstream sources without reading the log
afterpac -i --sources          # Browse indexed releases by package
afterpac --json > upgrade.json
afterpac --plain --checks      # Include local checks in plain text
```

The dashboard opens with items that may need attention. A wide terminal shows details beside the list. Press Enter for the full view on any screen.

| Key | Action |
| --- | --- |
| Up, Down or `k`, `j` | Move through the list or scroll a diff. |
| Tab, Shift+Tab or Left, Right | Switch categories. |
| `/` | Filter by name, version or status. Press Enter to keep the filter. |
| Enter | Inspect the selection or return to the list. |
| Esc | Go back or clear the filter. |
| Page Up, Page Down | Move one screen at a time. |
| Home, End or `g`, `G` | Jump to the first or last row. |
| `y` | Copy the suggested command, newest matching release URL or source URL. |
| `?` | Show or hide keyboard shortcuts. |
| `q` | Quit. |

Copying uses OSC 52. Your terminal may block clipboard writes. Review commands before running them, especially service restarts.

## What the report checks

The transaction comes from the last completed system upgrade in `/var/log/pacman.log`. afterpac reports later incomplete upgrades and unreadable package lines. It strips Arch epochs and package release suffixes, then lists releases newer than the old version through the new version. It flags missing sources, versions and notes. The bundled index covers 30 packages and 1,555 releases as of December 28, 2026.

Local checks describe the machine as it is now. A finding can predate the upgrade.

| Category | What afterpac reads |
| --- | --- |
| Config | `.pacnew` and `.pacsave` files under `/etc`. Only Enter opens the files for a diff. The preview accepts regular text files up to 64 KiB and 2,000 lines each. |
| Services | Readable `/proc` maps for systemd services under `system.slice` and your user manager. Deleted executable mappings under `/usr`, `/lib`, `/bin` or `/opt` suggest a restart. |
| Kernel | If the running kernel lacks a module tree in `/usr/lib/modules` but another kernel has one, afterpac recommends a reboot. |
| Links | Broken symbolic links under `/etc` and `/usr/bin`. |
| Orphans | Dependencies that `pacman -Qdtq` lists as unneeded. Check whether you still use them. |

A partial or unknown result means afterpac could not inspect everything. Run it as your regular user. Config diffs can contain private values and appear only inside the dashboard.

## Pipes, JSON and saved logs

Redirecting output, setting `NO_COLOR` or passing `--plain` keeps the original text report. Add `--checks` to include local findings. The dashboard also accepts `--interactive` and `--tui`. It runs in monochrome with `NO_COLOR` and falls back to text if either input or output is redirected.

`--json` writes one object with the index date, transaction timestamps, skipped and unreadable counts, package `changes` and local `checks`. Each change includes its action, old and new versions, source, releases, gaps and explanation. With `--sources --json` the object contains `index_date` and `sources` instead. Diagnostics go to stderr. Exit codes are 0 for a report, 1 for unreadable input or no completed upgrade, and 2 for invalid arguments.

The terminal report, dashboard and JSON include local checks for the default log. A different `--log PATH` skips them unless you pass `--checks`. Skipped checks appear as `null` in JSON. Use `--releases PATH` for a different release index.

Try the sample without reading your system log, then run the offline tests.

```sh
./afterpac -i --log tests/fixtures/pacman.log --releases tests/fixtures/releases.json
python3 -B -m unittest discover -v
```

[afterpac](https://github.com/qvost/afterpac) by Siddid Pandey
