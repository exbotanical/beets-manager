from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from beets_manager.checks.checks import Severity
from beets_manager.errors import LinkCollisionError, RuleError
from beets_manager.sharing.links import link_name

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from music_manager_runtime.actions import ActionRunner
    from music_manager_runtime.scan import PathPatterns

    from beets_manager.checks.checks import Finding
    from beets_manager.library.backend import LibraryBackend
    from beets_manager.library.records import AlbumRecord
    from beets_manager.sharing.links import LinkTree
    from beets_manager.sharing.rules import ShareRule
    from beets_manager.sharing.store import RuleStore

type AlbumChecker = Callable[[Sequence[Path], PathPatterns], Sequence[Finding]]


@dataclass(frozen=True, slots=True)
class Selection:
    rule: ShareRule
    albums: tuple[AlbumRecord, ...]


@dataclass(frozen=True, slots=True)
class SyncPlan:
    selections: tuple[Selection, ...]
    # Link name in the share, mapped to the album folder it points at.
    wanted: Mapping[Path, Path]
    unshared: tuple[Path, ...]

    @property
    def stopped(self) -> tuple[ShareRule, ...]:
        return tuple(s.rule for s in self.selections if not s.albums)


@dataclass(frozen=True, slots=True)
class SyncReport:
    shared: int
    checked: int
    findings: tuple[Finding, ...]
    changes: int
    dry_run: bool

    @property
    def blocked(self) -> bool:
        return any(f.severity is Severity.FAILURE for f in self.findings)


@dataclass(frozen=True, slots=True)
class ShareSettings:
    archive_subfolder: str
    dry_run: bool


@dataclass(frozen=True, slots=True)
class ShareService:
    """Keeps the share equal to the albums that the rules select."""

    library: LibraryBackend
    store: RuleStore
    links: LinkTree
    checker: AlbumChecker
    runner: ActionRunner
    settings: ShareSettings

    def rules(self) -> tuple[ShareRule, ...]:
        return self.store.load()

    def select(self, rules: Sequence[ShareRule]) -> tuple[Selection, ...]:
        return tuple(
            Selection(rule, tuple(self.library.albums(rule.selector(self.library))))
            for rule in rules
        )

    def add(self, rule: ShareRule) -> tuple[Selection, tuple[ShareRule, ...]]:
        """Store ``rule`` and return what it selects and the rules that result."""
        (selection,) = self.select([rule])
        if not selection.albums:
            message = f"no album matches: {rule.describe()}"
            raise RuleError(message)
        existing = self.store.load() if self.store.path.exists() else ()
        if not self.settings.dry_run:
            self.store.add(rule)
        return selection, (*existing, rule)

    def remove(self, rule: ShareRule) -> tuple[ShareRule, ...]:
        """Remove every rule equal to ``rule`` and return the rules that remain."""
        rules = self.store.load()
        remaining = tuple(stored for stored in rules if stored != rule)
        if len(remaining) == len(rules):
            message = f"no rule equals: {rule.describe()}"
            raise RuleError(message)
        if not self.settings.dry_run:
            _ = self.store.remove(rule)
        return remaining

    def plan(self, rules: Sequence[ShareRule]) -> SyncPlan:
        selections = self.select(rules)
        included = {a.id: a for s in selections if not s.rule.exclude for a in s.albums}
        excluded = {a.id for s in selections if s.rule.exclude for a in s.albums}
        wanted = self._wanted(
            [album for album_id, album in included.items() if album_id not in excluded]
        )
        current = self.links.links()
        unshared = tuple(
            target
            for name, target in sorted(wanted.items())
            if current.get(name) != target
        )
        return SyncPlan(selections, wanted, unshared)

    def apply(self, plan: SyncPlan, skip: PathPatterns) -> SyncReport:
        """Check the albums not yet shared, then change the links unless one failed."""
        checking = bool(plan.unshared) and not self.settings.dry_run
        findings = tuple(self.checker(plan.unshared, skip)) if checking else ()
        report = SyncReport(
            shared=len(plan.wanted),
            checked=len(plan.unshared) if checking else 0,
            findings=findings,
            changes=0,
            dry_run=self.settings.dry_run,
        )
        if report.blocked:
            return report
        return replace(
            report, changes=self.runner.run(self.links.reconcile(plan.wanted))
        )

    def _wanted(self, albums: Sequence[AlbumRecord]) -> dict[Path, Path]:
        wanted: dict[Path, Path] = {}
        for album in sorted(albums, key=lambda album: album.id):
            if album.path is None:
                continue
            name = link_name(
                album.path, self.library.directory, self.settings.archive_subfolder
            )
            if (other := wanted.get(name)) is not None:
                message = f"two albums would share as {name}: {other} and {album.path}"
                raise LinkCollisionError(message)
            wanted[name] = album.path
        return wanted
