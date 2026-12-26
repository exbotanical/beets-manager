import logging
import signal
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from music_manager_runtime.errors import ConfigError, LockHeldError
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController

from beets_manager.adapters.beets.paths import default_path_segments
from beets_manager.common.dirs import APP_NAME
from beets_manager.core.albums.vocabulary import genre_key
from beets_manager.core.lookup.sources import MANUAL, Sources
from beets_manager.core.plan.component import Gone
from beets_manager.interfaces.web.labels import name_label
from beets_manager.interfaces.web.models import (
    ENDED_STATES,
    REVIEW_STATES,
    JobDetail,
    JobProgressView,
    JobState,
    JobSummary,
    QueueView,
)
from beets_manager.interfaces.web.outcomes import reason_view
from beets_manager.interfaces.web.queue import review
from beets_manager.interfaces.web.queue.entries import Entry, searched, section
from beets_manager.interfaces.web.queue.import_ import import_album, kept_genres
from beets_manager.interfaces.web.queue.io import ContextIO
from beets_manager.interfaces.web.queue.log import QueueLog
from beets_manager.interfaces.web.queue.lookups import LookupLane
from beets_manager.interfaces.web.queue.plan import (
    Replan,
    judged,
    plan_release,
    prepare,
)
from beets_manager.interfaces.web.queue.progress import JobProgress
from beets_manager.interfaces.web.queue.reasons import Closing, JobError, Locked
from beets_manager.interfaces.web.queue.session import QueueSession
from beets_manager.interfaces.web.queue.views import (
    album_folder,
    pending_view,
    release_view,
)
from beets_manager.interfaces.web.queue.vocabulary import picker_options
from beets_manager.workflows.library import mutating
from beets_manager.workflows.plan import release_scanner

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Sequence
    from pathlib import Path

    from beets_manager.core.library.backend import Candidate
    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.models import GenreOption, Refusal, ReleaseView
    from beets_manager.interfaces.web.queue.batch import UndoRecord
    from beets_manager.interfaces.web.queue.commands import Batch
    from beets_manager.interfaces.web.queue.entries import Choice
    from beets_manager.interfaces.web.queue.import_ import AlbumResult
    from beets_manager.interfaces.web.queue.io import QueueDependencies
    from beets_manager.interfaces.web.queue.reasons import JobReason
    from beets_manager.workflows.context import AppContext

log = logging.getLogger(__name__)

LOCK_POLL_SECONDS = 0.5
CLOSED = "the server is stopping"


class UnknownJobError(LookupError):
    pass


class JobConflictError(Exception):
    """A request that the state of a job, or of the queue, refuses."""


class JobsRefusedError(JobConflictError):
    """A command that the state of jobs refuses; ``names`` names their releases."""

    def __init__(self, *, kind: Refusal, names: Sequence[str]) -> None:
        super().__init__(f"{kind}: {', '.join(names)}")
        self.kind: Refusal = kind
        self.names: tuple[str, ...] = tuple(names)


@dataclass(slots=True, eq=False)
class Job:
    """One release folder in the queue: its state, its entry, and its last view.

    ``view`` and ``folder``, the album folder of a ready release, are what the
    queue publishes; ``entry`` belongs to the lane that works on the job.
    """

    id: str
    release: Release
    view: ReleaseView
    progress: JobProgress = field(default_factory=JobProgress)
    shutdown: ShutdownController = field(
        default_factory=lambda: ShutdownController(_ignore)
    )
    entry: Entry | None = None
    folder: Path | None = None
    reason: JobReason | None = None
    # The release that the job's match is forced to, as import --identify forces it.
    release_id: str | None = None
    # The candidates of the job's last search, which a forced match does not run.
    candidates: tuple[Candidate, ...] = ()
    # The components that the job's next plan runs again, all of them when empty,
    # after it reads the release's folder again.
    rerun: frozenset[str] | None = None
    # The queue's version when ``view`` last changed.
    revision: int = 0

    @property
    def state(self) -> JobState:
        return self.progress.stage.state

    @property
    def name(self) -> str:
        return name_label(self.release.path).text


@dataclass(frozen=True, slots=True)
class Enqueued:
    """The jobs that a request queued, and the releases whose live jobs it skipped."""

    jobs: list[Job]
    skipped: list[Release]


class ImportQueue:
    """The jobs of the web app: each plans in parallel, and imports one at a time.

    Up to ``workers`` jobs plan at once, and their checks share ``workers`` file
    slots; lookups take the lookup lane one at a time; the import lane imports one
    album at a time, in the order of submission, each under the mutation lock.
    A review command changes its jobs alone.
    """

    def __init__(self, dependencies: QueueDependencies, workers: int) -> None:
        self._dependencies: QueueDependencies = dependencies
        self._lock: threading.Lock = threading.Lock()
        self._changed: threading.Condition = threading.Condition(self._lock)
        self._review: threading.Lock = threading.Lock()
        self._session_lock: threading.Lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._imports: list[Job] = []
        self._importing: Job | None = None
        self._version: int = 0
        self._imported: int = 0
        self._closing: bool = False
        self._undo: UndoRecord | None = None
        self._added: list[str] = []
        self._options: tuple[tuple[int, int], list[GenreOption], list[str]] | None = (
            None
        )
        self._session: QueueSession | None = None
        # The libraries of the session, which close() closes.
        self._resources: ExitStack = ExitStack()
        self.log: QueueLog = QueueLog()
        self._started: datetime = datetime.now(UTC).astimezone()
        self._slots: threading.BoundedSemaphore = threading.BoundedSemaphore(workers)
        self._shutdown: ShutdownController = ShutdownController(self._notify)
        self._planning: ThreadPoolExecutor = ThreadPoolExecutor(
            workers, thread_name_prefix="plan"
        )
        # close() joins the lane; a process that never closes the queue still exits.
        self._lane: threading.Thread = threading.Thread(
            target=self._import_lane, name="import", daemon=True
        )
        self._lane.start()

    def snapshot(self) -> QueueView:
        session = self.session()
        genres, categories = self._picker(session)
        with self._lock:
            self._end_gone()
            places = self._places()
            shared = _shared(self._jobs.values())
            return QueueView(
                version=self._version,
                jobs=[
                    _summary(job, places.get(job.id), shared)
                    for job in self._jobs.values()
                ],
                sources=session.sources.describe(),
                manual=MANUAL in session.sources.enabled,
                genre_options=genres,
                category_options=categories,
                added_genres=list(self._added),
                undo=None if self._undo is None else self._undo.description,
            )

    def progress(self) -> tuple[int, list[JobProgressView]]:
        """Return the queue's version, and each job's state and progress."""
        with self._lock:
            self._end_gone()
            places = self._places()
            return self._version, [
                _progress_view(job, places.get(job.id)) for job in self._jobs.values()
            ]

    def detail(self, job_id: str) -> JobDetail:
        """Return the job's release view, at the revision of its last change."""
        with self._lock:
            job = self._found(job_id)
            return JobDetail(id=job.id, revision=job.revision, release=job.view)

    def job(self, job_id: str) -> Job:
        with self._lock:
            found = self._jobs.get(job_id)
        if found is None:
            raise UnknownJobError(job_id)
        return found

    def busy(self) -> bool:
        """Return whether a job has not ended."""
        with self._lock:
            return any(job.state not in ENDED_STATES for job in self._jobs.values())

    def enqueue(
        self,
        releases: Sequence[Release],
        release_id: str | None = None,
        rerun: frozenset[str] | None = None,
    ) -> Enqueued:
        """Queue a job for each release that has no live job, and skip the others.

        ``release_id`` forces each job's match to that release. Each job's plan runs
        the components that ``rerun`` names again, every one when it is empty.
        """
        template = default_path_segments()
        with self._lock:
            if self._closing:
                raise JobConflictError(CLOSED)
            live = {job.release.path for job in self._live()}
            skipped = [release for release in releases if release.path in live]
            jobs = [
                Job(
                    uuid.uuid4().hex,
                    release,
                    pending_view(release, template),
                    release_id=release_id,
                    rerun=rerun,
                )
                for release in releases
                if release.path not in live
            ]
            self._version += 1
            for job in jobs:
                job.revision = self._version
            self._jobs.update((job.id, job) for job in jobs)
        for job in jobs:
            _ = self._planning.submit(self._plan, job)
        return Enqueued(jobs, skipped)

    def override(
        self, job_id: str, check: str, *, enabled: bool, justification: str
    ) -> None:
        with self._commanding(job_id) as (job, entry, context):
            review.override(entry, check, enabled=enabled, why=justification)
            review.rejudge(context, self.session(), entry)
            self._publish(job, entry)

    def identify(self, job_id: str, release_id: str) -> None:
        """Match a job in review against ``release_id``, which its re-runs keep.

        A plan that cannot run is a conflict, which leaves the job as it was.
        """
        with self._commanding(job_id) as (job, entry, context):
            try:
                review.identify(context, self.session(), entry, release_id)
            except review.NotReplannedError as error:
                raise JobConflictError(str(error)) from None
            job.release_id, job.candidates = release_id, entry.searched
            self._publish(job, entry)

    def rerun(self, job_id: str, checks: frozenset[str]) -> None:
        """Plan a job in review again, from its folder as it is now.

        The components that ``checks`` names, every one when it is empty, and each
        that depends on them run again, whatever is cached.
        """
        template = default_path_segments()
        with self._review, self._lock:
            job = self._found(job_id)
            if job.state not in REVIEW_STATES:
                raise JobsRefusedError(kind="not_in_review", names=[job.name])
            _ = job.progress.mark(JobState.QUEUED)
            job.rerun = checks
            job.entry, job.folder, job.reason = None, None, None
            job.view = pending_view(job.release, template)
            self._undo = None
            self._version += 1
            job.revision = self._version
        _ = self._planning.submit(self._plan, job)

    def choose(self, job_id: str, choice: Choice) -> None:
        with self._commanding(job_id) as (job, entry, _):
            review.choose(self.session(), entry, choice)
            self._publish(job, entry)

    def add_genre(self, genre: str) -> None:
        """Offer a genre that neither the library nor the known genres have."""
        with self._lock:
            self._added.append(genre)
            self._version += 1

    def batch(self, batch: Batch) -> None:
        """Change several jobs as one change, which ``undo`` restores."""
        with self._review, self._dependencies.runtime.bound():
            jobs = self._reviewed(batch.jobs)
            entries = _entries(jobs)
            with self._context(self._shutdown, ProgressState()) as context:
                self._undo = review.apply_batch(context, self.session(), entries, batch)
            for job in jobs:
                self._publish(job, entries[job.id])
            self._offer(batch.change.add_genres)

    def undo(self) -> None:
        """Restore each job of the last batch as it was before it."""
        with self._review, self._dependencies.runtime.bound():
            record = self._undo
            if record is None:
                message = "no batch to undo"
                raise JobConflictError(message)
            jobs = self._reviewed(list(record.before))
            entries = _entries(jobs)
            self._undo = None
            with self._context(self._shutdown, ProgressState()) as context:
                review.restore(context, self.session(), entries, record)
            for job in jobs:
                self._publish(job, entries[job.id])

    def submit(self, job_ids: Sequence[str]) -> None:
        """Queue the ready jobs ``job_ids`` for import, in order."""
        with self._review, self._lock:
            jobs = [self._found(job_id) for job_id in dict.fromkeys(job_ids)]
            if refused := [job for job in jobs if job.state is not JobState.READY]:
                raise JobsRefusedError(kind="not_ready", names=_names(refused))
            for job in jobs:
                _ = job.progress.mark(JobState.IMPORT_QUEUED)
                job.reason = None
            self._imports.extend(jobs)
            self._undo = None
            self._version += 1
            self._changed.notify_all()

    def cancel(self, job_ids: Sequence[str]) -> None:
        """Cancel each of ``job_ids``; refused while one has begun importing."""
        with self._lock:
            jobs = [self._found(job_id) for job_id in dict.fromkeys(job_ids)]
            if refused := [job for job in jobs if not _cancellable(job)]:
                raise JobsRefusedError(kind="not_cancellable", names=_names(refused))
            self._cancel(jobs)

    def cancel_all(self) -> None:
        """Cancel every job that has not begun importing."""
        with self._lock:
            self._cancel([job for job in self._jobs.values() if _cancellable(job)])

    def clear(self) -> None:
        """Remove the ended jobs from the queue."""
        with self._lock:
            ended = [job.id for job in self._jobs.values() if job.state in ENDED_STATES]
            for job_id in ended:
                del self._jobs[job_id]
            self._version += 1

    def session(self) -> QueueSession:
        """Return the session of the queue, which opens the live library once."""
        with self._session_lock:
            if self._session is None:
                self._session = self._open_session()
            return self._session

    def close(self) -> None:
        """Stop as SIGTERM stops an import: the album in progress finishes.

        Every other job is cancelled, and the lanes' threads are waited for.
        """
        with self._lock:
            if not self._closing:
                self._closing = True
                self._cancel([job for job in self._jobs.values() if _cancellable(job)])
                self._shutdown.receive(signal.SIGTERM)
                self._changed.notify_all()
        self._lane.join()
        self._planning.shutdown(wait=True, cancel_futures=True)
        if self._session is not None:
            self._session.lookups.close()
        self._resources.close()

    def _plan(self, job: Job) -> None:
        if job.state is not JobState.QUEUED:
            return
        try:
            with self._dependencies.runtime.bound():
                entry = self._planned(job)
        except Exception as error:
            log.exception("planning the job %s failed", job.id)
            self._end(job, JobState.ERROR, JobError(str(error)))
            return
        if entry is None:
            self._end(job, JobState.CANCELLED, None)
        else:
            with self._dependencies.runtime.bound():
                self._publish(job, entry)

    def _planned(self, job: Job) -> Entry | None:
        """Return the job's planned entry; None once the job is cancelled."""
        session = self.session()

        def waiting() -> None:
            _ = job.progress.mark(JobState.LOOKING_UP)

        with self._context(job.shutdown, job.progress) as context:
            rerun, job.rerun = job.rerun, None
            if rerun is not None:
                release = release_scanner(context).rescan(job.release)
                if release is None:
                    self._end(job, JobState.CANCELLED, Gone())
                    return None
                job.release = release
            replan = Replan(job.release_id, rerun)
            planned = plan_release(context, session, job.release, replan, waiting)
            if job.shutdown.draining:
                return None
            entry = Entry(judged(context, planned))
            entry.searched = job.candidates = searched(entry.planned, job.candidates)
            if not job.progress.mark(JobState.PREPARING):
                return None
            prepare(context, session, entry, None)
        return entry

    @contextmanager
    def _commanding(self, job_id: str) -> Generator[tuple[Job, Entry, AppContext]]:
        """Hold the review for a command of the job ``job_id``, which is in review.

        The command's context reports to the job's progress.
        """
        with self._review, self._dependencies.runtime.bound():
            (job,) = self._reviewed([job_id])
            entry = _entry(job)
            self._undo = None
            with self._context(self._shutdown, job.progress) as context:
                yield job, entry, context

    def _reviewed(self, job_ids: Iterable[str]) -> list[Job]:
        """Return the jobs ``job_ids``; each must be in a review section."""
        with self._lock:
            jobs = [self._found(job_id) for job_id in dict.fromkeys(job_ids)]
        if refused := [job for job in jobs if job.state not in REVIEW_STATES]:
            raise JobsRefusedError(kind="not_in_review", names=_names(refused))
        return jobs

    def _found(self, job_id: str) -> Job:
        found = self._jobs.get(job_id)
        if found is None:
            raise UnknownJobError(job_id)
        return found

    def _publish(self, job: Job, entry: Entry) -> None:
        """Publish the job's entry and its view, unless the job has ended."""
        view = release_view(entry, self.session().library)
        with self._lock:
            if not job.progress.mark(JobState(section(entry))):
                return
            job.entry, job.view, job.folder = entry, view, album_folder(entry)
            self._version += 1
            job.revision = self._version

    def _end(self, job: Job, state: JobState, reason: JobReason | None) -> None:
        with self._lock:
            if job.progress.mark(state):
                job.reason = reason
                self._version += 1

    def _offer(self, genres: Iterable[str]) -> None:
        """Offer each of ``genres`` that the pickers do not offer yet."""
        offered = {genre_key(option.name) for option in self._picker(self.session())[0]}
        with self._lock:
            self._added.extend(g for g in genres if genre_key(g) not in offered)
            self._version += 1

    def _cancel(self, jobs: Iterable[Job]) -> None:
        """Cancel ``jobs``; the caller holds the lock."""
        for job in jobs:
            if job.progress.mark(JobState.CANCELLED):
                job.reason = None
                job.shutdown.receive(signal.SIGINT)
                _ = self.log.write(f"{APP_NAME}: cancelled {job.name}\n")
        self._imports = [job for job in self._imports if _cancellable(job)]
        self._version += 1
        self._changed.notify_all()

    def _end_gone(self) -> None:
        """End each job whose folder is gone; the caller holds the lock.

        The import lane checks the folder of a job that waits for import or imports.
        """
        for job in self._jobs.values():
            if (
                job.state not in ENDED_STATES
                and job.state not in _IMPORT_LANE
                and not job.release.path.exists()
                and job.progress.mark(JobState.CANCELLED)
            ):
                job.reason = Gone()
                job.shutdown.receive(signal.SIGINT)
                _ = self.log.write(f"{APP_NAME}: {job.name} is gone\n")
                self._version += 1
                self._changed.notify_all()

    def _live(self) -> list[Job]:
        return [job for job in self._jobs.values() if job.state not in ENDED_STATES]

    def _places(self) -> dict[str, int]:
        """Return the place of each queued job, and of each job queued for import."""
        queued = [job for job in self._jobs.values() if job.state is JobState.QUEUED]
        waiting = [self._importing] if self._importing is not None else []
        lane = [
            job
            for job in (*waiting, *self._imports)
            if job.state is JobState.IMPORT_QUEUED
        ]
        places = {job.id: place for place, job in enumerate(queued, start=1)}
        places.update((job.id, place) for place, job in enumerate(lane, start=1))
        return places

    def _import_lane(self) -> None:
        with self._dependencies.runtime.bound():
            self._import_each()

    def _import_each(self) -> None:
        while (job := self._next_import()) is not None:
            try:
                result = self._import(job)
            except Exception as error:
                log.exception("importing the job %s failed", job.id)
                self._end(job, JobState.ERROR, JobError(str(error)))
            else:
                if result is not None:
                    self._finish(job, result)
            finally:
                with self._lock:
                    self._importing = None

    def _next_import(self) -> Job | None:
        """Wait for the next job queued for import; None once the queue closes."""
        with self._lock:
            _ = self._changed.wait_for(lambda: self._closing or bool(self._imports))
            if self._closing:
                return None
            self._importing = self._imports.pop(0)
            return self._importing

    def _import(self, job: Job) -> AlbumResult | None:
        """Import the job's album, waiting while another process holds the lock.

        None means that the job was cancelled, or the queue closed, first.
        """
        session = self.session()
        with self._context(self._shutdown, job.progress) as context:
            while self._waits(job):
                try:
                    with mutating(context, lambda: session.library, dry_run=False):
                        if not self._begins(job):
                            return None
                        return import_album(
                            context, session, _entry(job), job.progress.album
                        )
                except LockHeldError:
                    self._locked(job)
        return None

    def _waits(self, job: Job) -> bool:
        """Return whether the job still waits for its import."""
        with self._lock:
            if self._closing and job.progress.mark(JobState.CANCELLED):
                job.reason = Closing()
                self._version += 1
            return job.state is JobState.IMPORT_QUEUED

    def _begins(self, job: Job) -> bool:
        with self._lock:
            if job.state is not JobState.IMPORT_QUEUED:
                return False
            _ = job.progress.mark(JobState.IMPORTING)
            job.reason = None
            self._version += 1
            return True

    def _locked(self, job: Job) -> None:
        """Say why the job waits, and wait a while, or until the queue changes."""
        with self._lock:
            if job.reason != Locked():
                job.reason = Locked()
                self._version += 1
            _ = self._changed.wait(LOCK_POLL_SECONDS)

    def _finish(self, job: Job, result: AlbumResult) -> None:
        """End the job as its import ended, once its added genres are known."""
        with self._lock:
            added = list(self._added)
        if genres := kept_genres(added, result.genres):
            try:
                _ = self._dependencies.settings.add_known_genres(genres)
            except ConfigError as error:
                _ = self.log.write(f"{APP_NAME}: {error}\n")
        with self._lock:
            _ = job.progress.mark(result.state)
            job.reason = result.reason
            if result.state is JobState.IMPORTED:
                self._imported += 1
            self._version += 1

    def _picker(self, session: QueueSession) -> tuple[list[GenreOption], list[str]]:
        """Return the pickers' options, computed again as the library or genres grow."""
        with self._lock:
            key = (len(self._added), self._imported)
            options, added = self._options, list(self._added)
        if options is not None and options[0] == key:
            return options[1], options[2]
        settings = self._dependencies.settings.load()
        with self._dependencies.runtime.bound():
            genres, categories = picker_options(settings, session.library, added)
        with self._lock:
            self._options = (key, genres, categories)
        return genres, categories

    def _open_session(self) -> QueueSession:
        runtime = self._dependencies.runtime
        with self._context(self._shutdown, ProgressState()) as context:
            sources = Sources.of(context.sources).loaded(runtime.loaded_plugins())
        library, importer = runtime.open_importer()
        _ = self._resources.callback(library.close)

        def copying() -> AppContext:
            return self._context(self._shutdown, ProgressState())

        lookups = LookupLane(runtime, sources, copying, lambda: self._imported)
        return QueueSession(sources, library, importer, lookups)

    def _context(
        self, shutdown: ShutdownController, progress: ProgressState
    ) -> AppContext:
        settings = self._dependencies.settings.load()
        io = ContextIO(
            settings, shutdown, self.log, progress, self._started, self._slots
        )
        return self._dependencies.contexts(io)

    def _notify(self, notice: str) -> None:
        _ = self.log.write(f"{APP_NAME}: {notice}\n")


def _ignore(notice: str) -> None:
    del notice


_IMPORT_LANE = frozenset({JobState.IMPORT_QUEUED, JobState.IMPORTING})


def _cancellable(job: Job) -> bool:
    return job.state is not JobState.IMPORTING and job.state not in ENDED_STATES


def _entry(job: Job) -> Entry:
    if job.entry is None:
        raise TypeError(job)
    return job.entry


def _entries(jobs: Iterable[Job]) -> dict[str, Entry]:
    return {job.id: _entry(job) for job in jobs}


def _names(jobs: Sequence[Job]) -> list[str]:
    return [job.name for job in jobs]


def _shared(jobs: Iterable[Job]) -> dict[Path, list[str]]:
    """Return the names of the ready jobs by their album folder."""
    shared: dict[Path, list[str]] = {}
    for job in jobs:
        if job.folder is not None and job.state is JobState.READY:
            shared.setdefault(job.folder, []).append(job.name)
    return shared


def _summary(job: Job, place: int | None, shared: dict[Path, list[str]]) -> JobSummary:
    view = job.view
    stage = job.progress.stage
    folder = [] if job.folder is None else shared.get(job.folder, [])
    preview = view.preview
    replaces = view.choice is not None and view.choice.replace
    return JobSummary(
        id=job.id,
        folder=view.id,
        name=view.name,
        not_utf8=view.not_utf8,
        raw_name=view.raw_name,
        state=stage.state,
        place=place,
        done=stage.done,
        total=stage.total,
        reason=None if job.reason is None else reason_view(job.reason),
        revision=job.revision,
        section=view.section,
        release_reason=view.reason,
        match=view.match,
        destination=view.destination,
        replacement=preview.replacement if preview is not None and replaces else None,
        shared_with=[name for name in folder if name != job.name],
    )


def _progress_view(job: Job, place: int | None) -> JobProgressView:
    stage = job.progress.stage
    return JobProgressView(
        id=job.id, state=stage.state, place=place, done=stage.done, total=stage.total
    )
