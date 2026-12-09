from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.checks.checks import Severity
from beets_manager.errors import LinkCollisionError, RuleError
from beets_manager.sharing.links import in_library, link_name

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence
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
    """The albums that a sync shares, and those of them not yet shared.

    A scoped plan covers only the albums of ``scope``, a set of album folders;
    ``others`` counts the albums that the rules select outside it and that the
    share lacks.
    """

    selections: tuple[Selection, ...]
    # The path of each album in the share, mapped to its album folder.
    wanted: Mapping[Path, Path]
    unshared: tuple[Path, ...]
    scope: frozenset[Path] | None = None
    others: int = 0

    @property
    def stopped(self) -> tuple[ShareRule, ...]:
        return tuple(s.rule for s in self.selections if not s.albums)


@dataclass(frozen=True, slots=True)
class SyncReport:
    """What a sync did; ``skipped`` lists each album folder that failed a check."""

    shared: int
    checked: int
    findings: tuple[Finding, ...]
    changes: int
    dry_run: bool
    skipped: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True)
class ShareSettings:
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
        """Plan the share of every album that ``rules`` select."""
        selections = self.select(rules)
        wanted = self._wanted(_selected(selections))
        return SyncPlan(selections, wanted, self.links.unshared(wanted))

    def plan_scoped(
        self, rules: Sequence[ShareRule], scope: Collection[Path]
    ) -> SyncPlan:
        """Plan the share of the albums in ``scope`` that ``rules`` select."""
        selections = self.select(rules)
        folders = frozenset(scope)
        selected = _selected(selections)
        wanted = self._wanted([a for a in selected if a.path in folders])
        library = self.library.directory
        backlog = {
            album.path.relative_to(library): album.path
            for album in selected
            if album.path is not None
            and album.path not in folders
            and in_library(album.path, library)
        }
        return SyncPlan(
            selections,
            wanted,
            self.links.unshared(wanted),
            folders,
            len(self.links.unshared(backlog)),
        )

    def apply(self, plan: SyncPlan, skip: PathPatterns) -> SyncReport:
        """Check the albums not yet shared, then link each album that passed.

        A full plan removes every other link but those of the albums that failed;
        a scoped plan removes none.
        """
        checking = bool(plan.unshared) and not self.settings.dry_run
        findings = tuple(self.checker(plan.unshared, skip)) if checking else ()
        failed = _failed(plan.unshared, findings)
        passed = {n: a for n, a in plan.wanted.items() if a not in failed}
        if plan.scope is None:
            kept = [name for name, album in plan.wanted.items() if album in failed]
            actions = self.links.reconcile(passed, kept)
        else:
            actions = self.links.link(passed)
        return SyncReport(
            shared=len(passed),
            checked=len(plan.unshared) if checking else 0,
            findings=findings,
            changes=self.runner.run(actions),
            dry_run=self.settings.dry_run,
            skipped=failed,
        )

    def _wanted(self, albums: Sequence[AlbumRecord]) -> dict[Path, Path]:
        wanted: dict[Path, Path] = {}
        for album in sorted(albums, key=lambda album: album.id):
            if album.path is None:
                continue
            name = link_name(album.path, self.library.directory)
            if (other := wanted.get(name)) is not None:
                message = f"two albums would share as {name}: {other} and {album.path}"
                raise LinkCollisionError(message)
            wanted[name] = album.path
        return wanted


def _selected(selections: Sequence[Selection]) -> list[AlbumRecord]:
    """Return the albums that an including rule selects and no excluding rule does."""
    included = {a.id: a for s in selections if not s.rule.exclude for a in s.albums}
    excluded = {a.id for s in selections if s.rule.exclude for a in s.albums}
    return [album for album_id, album in included.items() if album_id not in excluded]


def _failed(albums: Sequence[Path], findings: Sequence[Finding]) -> tuple[Path, ...]:
    """Return each album folder of ``albums`` that holds a failing file."""
    failing = [f.path for f in findings if f.severity is Severity.FAILURE]
    return tuple(
        album for album in albums if any(path.is_relative_to(album) for path in failing)
    )
