import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from music_manager_runtime.errors import ConfigError, LockHeldError

from beets_manager.actions.import_.admission import album_import, unchanged
from beets_manager.actions.import_.apply import album_changes
from beets_manager.actions.import_.questions import Decision, Skipped
from beets_manager.actions.import_.replacement import replaced_target
from beets_manager.actions.import_.scope import RunScope
from beets_manager.actions.import_.strip import strippable
from beets_manager.adapters.beets.paths import default_path_segments
from beets_manager.common.text import label
from beets_manager.core.albums.vocabulary import genre_key
from beets_manager.core.lookup.sources import MANUAL
from beets_manager.core.plan.plan import Skipped as Unplanned
from beets_manager.core.plan.plan import judge, skip_none
from beets_manager.interfaces.web.labels import release_key, text_label
from beets_manager.interfaces.web.models import (
    Phase,
    ReleaseStage,
    RunView,
    SummaryView,
)
from beets_manager.interfaces.web.run.batch import UndoRecord, describe, merged
from beets_manager.interfaces.web.run.entries import Choice, Entry, section
from beets_manager.interfaces.web.run.io import RunIO
from beets_manager.interfaces.web.run.state import (
    AddGenre,
    Batch,
    Cancel,
    Choose,
    Identify,
    Override,
    Submit,
    Undo,
    Wake,
)
from beets_manager.interfaces.web.run.views import (
    entry_path,
    pending_view,
    release_view,
    shared_folders,
)
from beets_manager.interfaces.web.run.vocabulary import picker_options
from beets_manager.workflows.library import folder_rules, mutating, replaced_directory
from beets_manager.workflows.plan import release_scanner
from beets_manager.workflows.session import (
    Outcome,
    Planning,
    ProposingLibrary,
    admitted_albums,
    apply_decisions,
    plan_releases,
    replan,
    share_scope,
    start_session,
    summarize,
)

if TYPE_CHECKING:
    import queue
    from collections.abc import Sequence
    from pathlib import Path

    from music_manager_runtime.signals import ShutdownController

    from beets_manager.actions.import_.apply import ApplyReport
    from beets_manager.core.albums.album import AlbumImport
    from beets_manager.core.config.model import Settings
    from beets_manager.core.library.backend import (
        AlbumImporter,
        LibraryBackend,
        PathSegment,
    )
    from beets_manager.core.plan.plan import Verdict
    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.models import GenreOption
    from beets_manager.interfaces.web.run.io import RunDependencies
    from beets_manager.interfaces.web.run.log import RunLog
    from beets_manager.interfaces.web.run.progress import PerReleaseProgress
    from beets_manager.interfaces.web.run.state import Command, RunState
    from beets_manager.workflows.context import AppContext
    from beets_manager.workflows.session import ImportSession

log = logging.getLogger(__name__)

DRAIN_NOTICE = "stopping after the work in progress; press Stop again to abort"
NOT_PLANNED = "it was not planned"
NOT_INCLUDED = "it was skipped in the review"
UNREADABLE = "its files cannot be read"


@dataclass(frozen=True, slots=True)
class RunChannels:
    """What a run's worker reads its commands from and reports through."""

    id: str
    shutdown: ShutdownController
    log: RunLog
    progress: PerReleaseProgress
    commands: queue.Queue[Command]
    state: RunState


@dataclass(frozen=True, slots=True)
class _Started:
    """The context of a run, its import session, and the live library."""

    context: AppContext
    session: ImportSession
    live: tuple[LibraryBackend, AlbumImporter]

    @property
    def library(self) -> LibraryBackend:
        return self.live[0]


@dataclass(slots=True)
class RunWorker:
    """Plans a run's releases, applies each command of its review, then imports.

    It runs on the run's own thread, which makes every beets and SQLite call of the
    run: beets keeps one database connection per thread.
    """

    dependencies: RunDependencies
    settings: Settings
    releases: tuple[Release, ...]
    channels: RunChannels
    _entries: dict[str, Entry] = field(default_factory=dict[str, Entry])
    _added: list[str] = field(default_factory=list[str])
    # The segments of the default path format, which a release has until planned.
    _template: tuple[PathSegment, ...] = ()
    # The pickers' options, and the number of added genres they were computed with.
    _options: tuple[int, list[GenreOption], list[str]] | None = None
    _undo: UndoRecord | None = None

    def __call__(self) -> None:
        channels = self.channels
        io = RunIO(self.settings, channels.shutdown, channels.log, channels.progress)
        try:
            with self.dependencies.contexts(io) as context:
                self._run(context)
        except Exception as error:
            log.exception("the run %s failed", channels.id)
            error_text = text_label(str(error))
            view = RunView(id=channels.id, phase=Phase.FINISHED, error=error_text)
            channels.state.publish(view)

    def _run(self, context: AppContext) -> None:
        context.shutdown.drain_notice = DRAIN_NOTICE
        session = start_session(
            context, self.dependencies.runtime, self._justify, dry_run=False
        )
        if session.live is None:
            raise AssertionError(session)
        run = _Started(context, session, session.live)
        self._template = default_path_segments()
        self.channels.state.publish_sources(session.sources)
        outcome = Outcome()

        def planned(verdict: Verdict | Unplanned) -> None:
            self._enter(run, verdict)
            self._publish(run, Phase.PLANNING)

        planning = Planning(None, skip_none)
        _ = plan_releases(
            context, session, self.releases, outcome, planning, on_planned=planned
        )
        refused = {refusal.folder: refusal.reason for refusal in outcome.refused}
        for release in self.releases:
            if release_key(release.path) not in self._entries:
                reason = refused.get(release.path, NOT_PLANNED)
                self._enter(run, Unplanned(release.path, reason))
        if context.shutdown.draining:
            self._publish(run, Phase.FINISHED)
            return
        self._publish(run, Phase.REVIEWING)
        self._review(run)

    def _enter(self, run: _Started, planned: Verdict | Unplanned) -> None:
        entry = Entry(planned)
        self._entries[release_key(entry_path(entry))] = entry
        self._build_album(run, entry)

    def _review(self, run: _Started) -> None:
        """Apply each command until Submit imports, or Cancel or a signal ends it."""
        while True:
            command = self.channels.commands.get()
            error: str | None = None
            match command:
                case Cancel():
                    self._publish(run, Phase.CANCELLED)
                    return
                case Wake() if run.context.shutdown.draining:
                    self._publish(run, Phase.CANCELLED)
                    return
                case Submit():
                    error = self._submit(run)
                    if error is None:
                        return
                case _:
                    self._apply(run, command)
            self._publish(run, Phase.REVIEWING, error)

    def _apply(self, run: _Started, command: Command) -> None:
        match command:
            case Override(release=release, check=check, enabled=enabled):
                self._undo = None
                entry = self._entries[release]
                _override(entry, check, enabled=enabled, why=command.justification)
                self._rejudge(run, entry)
            case Identify(release=release, release_id=release_id):
                self._undo = None
                self._identify(run, self._entries[release], release_id)
            case Choose(release=release):
                self._undo = None
                entry = self._entries[release]
                entry.choice = Choice(
                    command.category,
                    command.genres,
                    replace=command.replace,
                    include=command.include,
                )
                self._choose_paths(run, entry)
            case AddGenre(genre=genre):
                self._added.append(genre)
            case Batch():
                self._batch(run, command)
            case Undo():
                self._restore(run)
            case Submit() | Cancel() | Wake():
                pass

    def _batch(self, run: _Started, batch: Batch) -> None:
        """Override, then change the choice of, each release of ``batch``."""
        entries = {release: self._entries[release] for release in batch.releases}
        self._undo = UndoRecord(
            describe(batch),
            {key: (dict(e.overrides), e.choice) for key, e in entries.items()},
        )
        for override in batch.overrides:
            for release in override.releases:
                entry = entries[release]
                _override(
                    entry,
                    override.check,
                    enabled=override.enabled,
                    why=override.justification,
                )
                self._rejudge(run, entry)
        for release in batch.chosen:
            entry = entries[release]
            if entry.choice is None:
                continue
            changed = merged(entry.choice, batch.change)
            if changed != entry.choice:
                entry.choice = changed
                self._choose_paths(run, entry)
        offered = {genre_key(option.name) for option in self._picker(run)[0]}
        self._added.extend(
            genre
            for genre in batch.change.add_genres
            if genre_key(genre) not in offered
        )

    def _restore(self, run: _Started) -> None:
        """Undo the last batch: each release's overrides, then its choice."""
        record = self._undo
        self._undo = None
        if record is None:
            return
        for release, (overrides, choice) in record.before.items():
            entry = self._entries[release]
            if entry.overrides != overrides:
                entry.overrides = dict(overrides)
                self._rejudge(run, entry)
            if (
                entry.album is not None
                and choice is not None
                and choice != entry.choice
            ):
                entry.choice = choice
                self._choose_paths(run, entry)

    def _identify(self, run: _Started, entry: Entry, release_id: str) -> None:
        planned = entry.planned
        if isinstance(planned, Unplanned):
            return
        release = planned.plan.release
        replanned = replan(run.context, run.session, release, release_id)
        if isinstance(replanned, Unplanned):
            run.context.warn(f"{label(replanned.path)}: {replanned.reason}")
            return
        entry.planned = judge(replanned, skipping=entry.overrides.__contains__)
        self._build_album(run, entry)

    def _rejudge(self, run: _Started, entry: Entry) -> None:
        """Judge the entry's plan again; a release that stays ready keeps its choice."""
        planned = entry.planned
        if isinstance(planned, Unplanned):
            return
        entry.planned = judge(planned.plan, skipping=entry.overrides.__contains__)
        self._build_album(run, entry, kept=entry.choice)

    def _build_album(
        self, run: _Started, entry: Entry, kept: Choice | None = None
    ) -> None:
        """Prepare the entry's album, which the release's row shows meanwhile."""
        path = entry_path(entry)
        progress = self.channels.progress
        progress.mark(path, ReleaseStage.PREPARING)
        try:
            self._prepare(run, entry, kept)
        finally:
            progress.mark(path, ReleaseStage.PLANNED)

    def _prepare(self, run: _Started, entry: Entry, kept: Choice | None) -> None:
        """Set the album of an accepted entry; its choice is ``kept``, or the proposals.

        ``kept`` is the choice of a release that was ready before it was judged again.
        """
        entry.album, entry.changes, entry.choice = None, None, None
        entry.stripped, entry.chosen = {}, ()
        planned = entry.planned
        if isinstance(planned, Unplanned) or not planned.accepted:
            return
        context = run.context
        proposing = ProposingLibrary.of(context, run.library)
        try:
            album = album_import(
                planned.plan, run.library, proposing.vocabulary, run.session.sources
            )
            stripped = {f.source: strippable(f.source) for f in album.files}
        except OSError:
            reason = unchanged(release_scanner(context), planned.plan.release)
            entry.refused = reason or UNREADABLE
            return
        genres = tuple(genre.value for genre in album.genres)
        replacement = album.replacement
        target = (
            None
            if replacement is None
            else replaced_target(
                replacement.folder, run.library.directory, replaced_directory(context)
            )
        )
        decision = Decision(album, album.category.value, genres)
        entry.refused = ""
        entry.album = album
        entry.changes = album_changes(
            decision, album.files, target, folder_rules(context)
        )
        entry.stripped = stripped
        entry.choice = (
            Choice(album.category.value, genres, replace=False)
            if kept is None
            else kept
        )
        self._choose_paths(run, entry)

    def _choose_paths(self, run: _Started, entry: Entry) -> None:
        """Have beets compute where each file goes for the entry's choice."""
        album, choice = entry.album, entry.choice
        if album is None or choice is None:
            entry.chosen = ()
            return
        replacement = album.replacement
        fields = Decision(album, choice.category, choice.genres).fields()
        entry.chosen = run.session.lookup().matcher.chosen(
            album.files, fields, None if replacement is None else replacement.album_id
        )

    def _submit(self, run: _Started) -> str | None:
        """Import each included ready album; return why nothing was imported, if so.

        The lock is taken first, then interrupted imports are settled, and each
        plan is admitted again as an import from the command line admits it. A
        release that the review skipped is declined.
        """
        self._publish(run, Phase.APPLYING)
        outcome = Outcome()
        included: list[Verdict] = []
        for entry, verdict in self._ready():
            if entry.album is not None and entry.choice and not entry.choice.include:
                outcome.declined.append(Skipped(entry.album, NOT_INCLUDED))
            else:
                included.append(verdict)
        try:
            with mutating(run.context, lambda: run.library, dry_run=False):
                decisions = self._import(run, included, outcome)
        except LockHeldError as error:
            return text_label(str(error))
        self._remember_genres(run.context, decisions, outcome.report)
        self._publish(run, Phase.FINISHED, summary=_summary(outcome))
        return None

    def _ready(self) -> list[tuple[Entry, Verdict]]:
        """Return each ready entry and its verdict, in the order of the releases."""
        entries = (self._entries.get(release_key(r.path)) for r in self.releases)
        return [
            (entry, entry.planned)
            for entry in entries
            if entry is not None
            and section(entry) == "ready"
            and not isinstance(entry.planned, Unplanned)
        ]

    def _import(
        self, run: _Started, accepted: Sequence[Verdict], outcome: Outcome
    ) -> list[Decision | Skipped]:
        """Import the admitted albums as chosen, then share the imported ones."""
        context = run.context
        progress = self.channels.progress
        for verdict in accepted:
            progress.mark(verdict.plan.release.path, ReleaseStage.QUEUED)
        proposing = ProposingLibrary.of(context, run.library)
        albums = admitted_albums(context, run.session, proposing, accepted, outcome)
        decisions = [self._decision(album) for album in albums]
        outcome.declined.extend(d for d in decisions if isinstance(d, Skipped))
        for folder in (
            *(refusal.folder for refusal in outcome.refused),
            *(declined.album.folder for declined in outcome.declined),
        ):
            progress.mark(folder, ReleaseStage.SKIPPED)
        apply_decisions(
            context,
            run.live,
            accepted,
            decisions,
            outcome,
            on_album=self.channels.progress.album,
        )
        code = summarize(context, outcome, dry_run=False)
        report = outcome.report
        scope = RunScope(tuple(verdict.plan.release for verdict in accepted))
        if report is not None:
            scope = scope.imported(report.albums, report.replaced)
        _ = share_scope(context, run.library, scope, code)
        return decisions

    def _decision(self, album: AlbumImport) -> Decision | Skipped:
        choice = self._entries[release_key(album.folder)].choice
        if choice is None:
            raise AssertionError(album.folder)
        if album.replacement is not None and not choice.replace:
            return Skipped(album, f"not replacing {album.replacement.folder}")
        return Decision(album, choice.category, choice.genres)

    def _remember_genres(
        self,
        context: AppContext,
        decisions: Sequence[Decision | Skipped],
        report: ApplyReport | None,
    ) -> None:
        """Add to the known genres each genre added in the run that an import kept."""
        imported = set(() if report is None else report.sources)
        carried = {
            genre_key(genre)
            for decision in decisions
            if isinstance(decision, Decision) and decision.album.folder in imported
            for genre in decision.genres
        }
        genres = [genre for genre in self._added if genre_key(genre) in carried]
        if not genres:
            return
        try:
            _ = self.dependencies.settings.add_known_genres(genres)
        except ConfigError as error:
            context.warn(str(error))

    def _justify(self, folder: Path, check: str, suggested: str) -> str:
        entry = self._entries[release_key(folder)]
        return entry.overrides.get(check, "").strip() or suggested

    def _publish(
        self,
        run: _Started,
        phase: Phase,
        error: str | None = None,
        summary: SummaryView | None = None,
    ) -> None:
        library = run.library
        sources = run.session.sources
        genres, categories = self._picker(run)
        entries = [self._entries.get(release_key(r.path)) for r in self.releases]
        shared = shared_folders(entry for entry in entries if entry is not None)
        view = RunView(
            id=self.channels.id,
            phase=phase,
            error=error,
            sources=sources.describe(),
            manual=MANUAL in sources.enabled,
            releases=[
                pending_view(release, self._template)
                if entry is None
                else release_view(entry, library, shared)
                for release, entry in zip(self.releases, entries, strict=True)
            ],
            genre_options=genres,
            category_options=categories,
            added_genres=list(self._added),
            summary=summary,
            undo=None if self._undo is None else self._undo.description,
        )
        self.channels.state.publish(view)

    def _picker(self, run: _Started) -> tuple[list[GenreOption], list[str]]:
        """Return the pickers' options, computed again once a genre is added."""
        options = self._options
        if options is None or options[0] != len(self._added):
            genres, categories = picker_options(
                run.context.settings, run.library, self._added
            )
            options = (len(self._added), genres, categories)
            self._options = options
        return options[1], options[2]


def _override(entry: Entry, check: str, *, enabled: bool, why: str) -> None:
    """Accept, or no longer accept, the failures of ``check`` of the entry."""
    if enabled:
        entry.overrides[check] = why
    else:
        _ = entry.overrides.pop(check, None)


def _summary(outcome: Outcome) -> SummaryView:
    report = outcome.report
    vanished = () if report is None else report.vanished
    failed = () if report is None else report.failed
    return SummaryView(
        imported=0 if report is None else report.imported,
        refused=[
            *(f"{label(r.folder)}: {text_label(r.reason)}" for r in outcome.refused),
            *(f"{label(v.folder)}: {text_label(v.reason)}" for v in vanished),
            *(
                f"{label(d.album.folder)}: {text_label(d.reason)}"
                for d in outcome.declined
            ),
        ],
        failed=[f"{label(f.folder)}: {text_label(str(f.error))}" for f in failed],
        interrupted=False if report is None else report.interrupted,
    )
