from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.actions.share.links import in_library, link_name, under_any
from beets_manager.actions.share.override import CheckedFiles
from beets_manager.common.errors import LinkCollisionError, RuleError
from beets_manager.core.checks.checks import Severity
from beets_manager.core.checks.overrides import (
    OVERRIDES_FIELD,
    AlbumOverrides,
    with_lines,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence
    from pathlib import Path

    from music_manager_runtime.actions import ActionRunner

    from beets_manager.actions.share.links import LinkTree
    from beets_manager.actions.share.override import Overriding
    from beets_manager.actions.share.rules import ShareRule
    from beets_manager.actions.share.store import RuleStore
    from beets_manager.core.checks.checks import Finding
    from beets_manager.core.checks.overrides import Overrides
    from beets_manager.core.library.backend import LibraryBackend
    from beets_manager.core.library.records import AlbumRecord

type AlbumChecker = Callable[[Sequence[Path], Overrides], CheckedFiles]


@dataclass(frozen=True, slots=True)
class Selection:
    rule: ShareRule
    albums: tuple[AlbumRecord, ...]


@dataclass(frozen=True, slots=True)
class SyncPlan:
    """The albums that a sync shares, and those of them not yet shared.

    A scoped plan covers only the albums of ``scope``, a set of album folders;
    ``others`` counts the albums that the rules select outside it and that the
    share lacks, and ``retired`` holds the path in the share of each album that
    the run removed from the library and that no album outside ``scope`` shares.
    """

    selections: tuple[Selection, ...]
    # The path of each album in the share, mapped to its album folder.
    wanted: Mapping[Path, Path]
    unshared: tuple[Path, ...]
    # The library album of each folder of ``wanted``.
    albums: Mapping[Path, AlbumRecord]
    scope: frozenset[Path] | None = None
    others: int = 0
    retired: tuple[Path, ...] = ()

    @property
    def stopped(self) -> tuple[ShareRule, ...]:
        return tuple(s.rule for s in self.selections if not s.albums)


@dataclass(frozen=True, slots=True)
class SyncReport:
    """What a sync did; ``skipped`` lists each album folder that failed a check.

    ``recorded`` counts the overrides that the sync recorded.
    """

    shared: int
    checked: int
    findings: tuple[Finding, ...]
    changes: int
    dry_run: bool
    skipped: tuple[Path, ...] = ()
    recorded: int = 0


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
        selected = _selected(selections)
        wanted = self._wanted(selected)
        unshared = self.links.unshared(wanted)
        return SyncPlan(selections, wanted, unshared, _by_folder(selected))

    def plan_scoped(
        self,
        rules: Sequence[ShareRule],
        scope: Collection[Path],
        removed: Collection[Path] = (),
    ) -> SyncPlan:
        """Plan the share of the albums in ``scope`` that ``rules`` select.

        ``removed`` holds the folder of each album that the run removed from the
        library, whose links the plan removes.
        """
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
            _by_folder(selected),
            folders,
            len(self.links.unshared(backlog)),
            self._retired(removed, folders),
        )

    def apply(self, plan: SyncPlan, overriding: Overriding) -> SyncReport:
        """Check the albums not yet shared, then link each album that passed.

        A failure passes when the album records its override, or when
        ``overriding`` overrides it, which records the override once the links
        changed. A full plan removes every other link but those of the albums
        that failed; a scoped plan removes only the links of its retired albums,
        except under the name of an album that failed. An ``overriding`` that matches
        only failures that no override accepts stops the sync before any link
        changes.
        """
        checking = bool(plan.unshared) and not self.settings.dry_run
        recorded = AlbumOverrides([plan.albums[album] for album in plan.unshared])

        def overridden(finding: Finding) -> bool:
            return overriding.overrides(recorded, finding)

        checked = (
            self.checker(plan.unshared, overridden)
            if checking
            else CheckedFiles((), ())
        )
        overriding.ensure_overridable(checked.findings)
        failed = _failed(plan.unshared, checked.findings)
        records = {
            album: lines
            for album in plan.unshared
            if album not in failed
            and (lines := overriding.records(album, checked, recorded))
        }
        passed = {n: a for n, a in plan.wanted.items() if a not in failed}
        kept = [name for name, album in plan.wanted.items() if album in failed]
        if plan.scope is None:
            actions = self.links.reconcile(passed, kept)
        else:
            retired = [name for name in plan.retired if not under_any(name, kept)]
            actions = self.links.link(passed, retired)
        changes = self.runner.run(actions)
        self._record(plan, records)
        return SyncReport(
            shared=len(passed),
            checked=len(plan.unshared) if checking else 0,
            findings=checked.findings,
            changes=changes,
            dry_run=self.settings.dry_run,
            skipped=failed,
            recorded=sum(len(lines) for lines in records.values()),
        )

    def _record(self, plan: SyncPlan, records: Mapping[Path, Sequence[str]]) -> None:
        for folder, lines in records.items():
            album = plan.albums[folder]
            text = with_lines(album.check_overrides, lines)
            self.library.set_fields(album.id, {OVERRIDES_FIELD: text})

    def _retired(
        self, removed: Collection[Path], scope: Collection[Path]
    ) -> tuple[Path, ...]:
        """Return the path in the share of each folder of ``removed``.

        A folder that holds, or lies in, the folder of a library album outside
        ``scope`` is left out, so that no link of that album goes.
        """
        library = self.library.directory
        outside = [
            album.path
            for album in self.library.albums()
            if album.path is not None and album.path not in scope
        ]
        return tuple(
            link_name(folder, library)
            for folder in removed
            if in_library(folder, library)
            and not any(_overlap(folder, other) for other in outside)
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


def _by_folder(albums: Sequence[AlbumRecord]) -> dict[Path, AlbumRecord]:
    return {album.path: album for album in albums if album.path is not None}


def _overlap(one: Path, other: Path) -> bool:
    return one.is_relative_to(other) or other.is_relative_to(one)


def _failed(albums: Sequence[Path], findings: Sequence[Finding]) -> tuple[Path, ...]:
    """Return each album folder of ``albums`` that holds a failing file."""
    failing = [f.path for f in findings if f.severity is Severity.FAILURE]
    return tuple(
        album for album in albums if any(path.is_relative_to(album) for path in failing)
    )
