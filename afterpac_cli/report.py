"""One transaction and its upstream coverage, shared by every output mode."""

from collections.abc import Iterator
from dataclasses import asdict, dataclass
from functools import cached_property

from .checks import Finding
from .log import Change, Upgrade
from .releases import Coverage, Index, Source, match_notes


def printable(value: str | None) -> str:
    if value is None:
        return "none"
    return "".join(char if char.isprintable() else "?" for char in value)


def count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


@dataclass(frozen=True)
class Package:
    change: Change
    source: Source | None
    coverage: Coverage


@dataclass
class Report:
    index: Index
    upgrade: Upgrade | None = None  # --sources needs only the index.
    checks: list[Finding] | None = None

    @cached_property
    def packages(self) -> list[Package]:
        packages = []
        if self.upgrade:
            for change in self.upgrade.changes:
                source = self.index.packages.get(change.package)
                packages.append(Package(change, source, match_notes(change, source)))
        return packages

    @property
    def warnings(self) -> list[str]:
        warnings = []
        if self.upgrade:
            skipped = self.upgrade.later_incomplete
            if skipped:
                warnings.append(f"Skipped {count(skipped, 'later incomplete system upgrade transaction')}.")
            failed = self.upgrade.unreadable
            if failed:
                warnings.append(f"Coverage gap. {count(failed, 'package change line')} could not be read.")
        return warnings

    def plain(self) -> Iterator[str]:
        if not self.upgrade:
            yield f"{len(self.index.packages)} upstream sources indexed on {self.index.as_of}\n"
            for name, source in sorted(self.index.packages.items()):
                yield f"{name:<15} {source.url}"
                if source.issue:
                    yield f"{'':<15} Coverage gap. {source.issue}"
            return

        yield f"System upgrade completed at {printable(self.upgrade.completed)}"
        yield f"{count(len(self.packages), 'package change')}. Upstream index dated {self.index.as_of}."
        yield from self.warnings
        for package in self.packages:
            change, coverage = package.change, package.coverage
            action = f"  [{change.action}]" if change.action != "upgraded" else ""
            yield f"\n{change.package}  {printable(change.old)} -> {printable(change.new)}{action}"
            if coverage.explanation:
                yield f"  {coverage.explanation}"
            for release in coverage.matches:
                yield f"  {release.version}  {release.url}"
            for gap in coverage.gaps:
                yield f"  Coverage gap. {gap}"
            if package.source:
                yield f"  Source  {package.source.url}"
        if self.checks is not None:
            yield "\nOn this machine"
            for item in self.checks:
                yield f"{item.category}  [{item.status}]  {printable(item.title)}  {printable(item.detail)}"

    def as_json(self) -> dict:
        date = self.index.as_of.isoformat()
        if not self.upgrade:
            return {"index_date": date, "sources": [
                {"package": name, "url": source.url, "issue": source.issue, "releases": len(source.releases)}
                for name, source in sorted(self.index.packages.items())
            ]}
        return {
            "index_date": date,
            "started": self.upgrade.started,
            "completed": self.upgrade.completed,
            "later_incomplete": self.upgrade.later_incomplete,
            "unreadable": self.upgrade.unreadable,
            "changes": [{
                **asdict(package.change),
                "source": package.source.url if package.source else None,
                "releases": [{"version": r.version, "url": r.url} for r in package.coverage.matches],
                "gaps": package.coverage.gaps,
                "explanation": package.coverage.explanation,
            } for package in self.packages],
            "checks": None if self.checks is None else [asdict(f) for f in self.checks],
        }
