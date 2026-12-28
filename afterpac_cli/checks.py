"""Read local Arch state. Only an explicit inspection opens a config file."""

import errno
import os
import re
import shlex
import stat
import subprocess
from dataclasses import dataclass
from difflib import unified_diff
from pathlib import Path


@dataclass(frozen=True)
class Finding:
    category: str
    status: str
    title: str
    detail: str
    command: str | None = None


def preview(*args: str) -> str | None:
    # Never offer a multiline or control-bearing command to the clipboard.
    return shlex.join(args) if all(arg.isprintable() for arg in args) else None


def config_pair(path: Path) -> tuple[Path, Path]:
    active = path.with_suffix("")
    return (active, path) if path.suffix == ".pacnew" else (path, active)


def _read_config(path: Path) -> list[str]:
    # A path may have changed since the scan. Reject symlinks and special files.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as file:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Preview requires a regular file.")
        data = file.read(65537)
    lines = data.decode("utf-8", errors="replace").splitlines(keepends=True)
    if len(data) > 65536 or len(lines) > 2000:
        raise ValueError("File exceeds the preview limit. Use diff to compare it locally.")
    if b"\0" in data:
        raise ValueError("Cannot preview a binary file.")
    return lines


def config_diff(path: Path) -> list[str]:
    before, after = config_pair(path)
    try:
        old, new = _read_config(before), _read_config(after)
    except (OSError, ValueError) as exc:
        return [f"Cannot compare files. {exc}"]
    result = []
    for line in unified_diff(old, new, str(before), str(after), n=3):
        result.append(line.rstrip("\r\n").expandtabs(4))
        if not line.endswith("\n"):
            result.append(r"\ No newline at end of file")
    return result or ["The files are identical."]


def _file_finding(path: Path, config: bool) -> Finding | None:
    mode = path.lstat().st_mode
    if stat.S_ISLNK(mode):
        try:
            path.stat()
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                raise
            return Finding("Links", "broken", str(path), f"Cannot resolve {path.readlink()}.",
                           preview("pacman", "-Qo", "--", str(path)))
    elif config and stat.S_ISREG(mode) and path.suffix in (".pacnew", ".pacsave"):
        before, after = config_pair(path)
        detail = ("Compare the current file with the package default." if path.suffix == ".pacnew"
                  else "Compare the saved file with the current file, if it exists.")
        return Finding("Config", path.suffix[1:], str(path), detail,
                       preview("diff", "-u", "--", str(before), str(after)))
    return None


def file_checks(etc: Path, binaries: Path) -> list[Finding]:
    results = []
    for root in (etc, binaries):
        errors = []
        for directory, dirs, files in os.walk(root, onerror=errors.append):
            for name in sorted(dirs + files):
                try:
                    finding = _file_finding(Path(directory, name), root == etc)
                    if finding:
                        results.append(finding)
                except FileNotFoundError:
                    continue  # The directory changed during the scan.
                except OSError as exc:
                    errors.append(exc)
        if errors:
            for category in (("Config", "Links") if root == etc else ("Links",)):
                noun = "path" if len(errors) == 1 else "paths"
                results.append(Finding(category, "partial", f"{root} scan incomplete",
                                       f"Could not inspect {len(errors)} {noun}. Some results may be missing."))
    return results


def kernel_check(modules: Path, running: str) -> Finding:
    try:
        installed = []
        for path in modules.iterdir():
            try:
                if stat.S_ISDIR((path / "kernel").stat().st_mode):
                    installed.append(path.name)
            except (FileNotFoundError, NotADirectoryError):
                continue
    except OSError:
        return Finding("Kernel", "unknown", running, f"Could not inspect kernel modules in {modules}.")
    if running in installed:
        return Finding("Kernel", "ok", running, "The running kernel has modules on disk.", "uname -r")
    if not installed:
        return Finding("Kernel", "unknown", running, f"No kernel modules visible in {modules}.")
    return Finding("Kernel", "reboot", running,
                   f"The running kernel has no module tree. Installed kernels: {', '.join(sorted(installed))}.",
                   "ls -1 /usr/lib/modules")


def service_checks(proc: Path) -> list[Finding]:
    stale: dict[tuple[bool, str], set[str]] = {}
    uid = os.getuid()
    skipped = checked = 0
    try:
        processes = [p for p in proc.iterdir() if p.name.isdecimal()]
    except OSError:
        processes = []
    for process in processes:
        try:
            groups = (process / "cgroup").read_text(errors="replace").splitlines()
            group = next((line[3:] for line in groups if line.startswith("0::/")), "")
            unit = group.rsplit("/", 1)[-1]
            user = group.startswith(f"/user.slice/user-{uid}.slice/user@{uid}.service/")
            if not (user or group.startswith("/system.slice/")) or not unit.endswith(".service"):
                continue
            with (process / "maps").open(errors="replace") as maps:
                for line in maps:
                    if not line.endswith(" (deleted)\n"):
                        continue
                    fields = line.removesuffix(" (deleted)\n").split(maxsplit=5)
                    if len(fields) == 6 and "x" in fields[1] and fields[5].startswith(("/usr/", "/lib/", "/opt/", "/bin/")):
                        stale.setdefault((user, unit), set()).add(fields[5])
            checked += 1
        except (FileNotFoundError, ProcessLookupError):
            continue
        except OSError:
            skipped += 1
    results = []
    for (user, unit), files in sorted(stale.items()):
        command = ["systemctl", "--user"] if user else ["systemctl"]
        title = f"{unit} (user)" if user else unit
        results.append(Finding("Services", "restart", title, "Still using deleted code: " + ", ".join(sorted(files)),
                               preview(*command, "restart", "--", unit)))
    if skipped:
        noun = "process" if skipped == 1 else "processes"
        results.append(Finding("Services", "partial", "Service scan incomplete",
                               f"Could not inspect {skipped} {noun}. Some services may be missing."))
    elif not checked:
        results.append(Finding("Services", "unknown", "No service processes visible",
                               "This check needs readable systemd service groups and process maps."))
    return results


def orphan_checks() -> list[Finding]:
    try:
        result = subprocess.run(["pacman", "-Qdtq"], check=False, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, errors="replace", timeout=4)
    except (OSError, subprocess.TimeoutExpired):
        result = None
    # pacman returns 1 when the query matches no packages.
    if result and result.returncode == 1 and not result.stdout and not result.stderr:
        return []
    if not result or result.returncode or result.stderr:
        return [Finding("Orphans", "unknown", "Cannot list orphans", "Check the local pacman database.", "pacman -Qdtq")]
    return [Finding("Orphans", "orphan", name, "No installed package requires this dependency.",
                    preview("pacman", "-Qi", "--", name))
            for name in result.stdout.splitlines() if re.fullmatch(r"[a-zA-Z0-9@.+_-]+", name)]


def local_checks() -> list[Finding]:
    results = [*file_checks(Path("/etc"), Path("/usr/bin")), *service_checks(Path("/proc")),
               kernel_check(Path("/usr/lib/modules"), os.uname().release), *orphan_checks()]
    order = {"reboot": 0, "restart": 1, "pacnew": 2, "pacsave": 2, "broken": 3, "ok": 4, "orphan": 6}
    return sorted(results, key=lambda f: (order.get(f.status, 5), f.title))
