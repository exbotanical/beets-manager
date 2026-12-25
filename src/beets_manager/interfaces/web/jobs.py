from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Header, HTTPException
from fastapi import Path as PathParam
from fastapi.sse import EventSourceResponse
from music_manager_runtime.errors import UsageError

from beets_manager.actions.import_.sheet import with_errors
from beets_manager.adapters.beets.manual import BeetsManualSheets
from beets_manager.core.checks.overrides import single_line
from beets_manager.core.lookup.sources import MANUAL
from beets_manager.interfaces.web.contexts import request_context
from beets_manager.interfaces.web.events import QueueEvents, queue_events
from beets_manager.interfaces.web.folders import web_folder
from beets_manager.interfaces.web.labels import name_label, release_key
from beets_manager.interfaces.web.models import (
    BatchOverride,
    BatchRequest,
    CancelRequest,
    ChoiceRequest,
    Empty,
    EnqueueRequest,
    EnqueueResult,
    FolderName,
    GenreRequest,
    IdentifyRequest,
    JobDetail,
    JobsRefused,
    JobsRequest,
    ManualSheet,
    OverrideRequest,
    QueueView,
    RefusedJobsView,
    ReleaseView,
    RerunRequest,
)
from beets_manager.interfaces.web.queue.commands import (
    Batch,
    CheckOverride,
    ChoiceChange,
)
from beets_manager.interfaces.web.queue.entries import Choice
from beets_manager.interfaces.web.queue.manager import (
    JobConflictError,
    JobsRefusedError,
    UnknownJobError,
)
from beets_manager.workflows.identify import names_release
from beets_manager.workflows.plan import select_releases

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.queue.manager import ImportQueue, Job
    from beets_manager.interfaces.web.services import Services

NO_JOB = "the queue has no such job"
# A command that the state of its jobs refuses answers 409 with a body of this model.
REFUSED: dict[int | str, dict[str, type[JobsRefused]]] = {409: {"model": JobsRefused}}
# The pattern of the ID by which the queue names a job.
JOB_ID = r"^[0-9a-f]{32}$"

type JobId = Annotated[str, PathParam(pattern=JOB_ID)]


def jobs_router(services: Services) -> APIRouter:
    router = APIRouter()
    _queue_routes(router, services)
    _lane_routes(router, services)
    _job_routes(router, services)
    _batch_routes(router, services)
    return router


def _queue_routes(router: APIRouter, services: Services) -> None:
    queue = services.queue

    @router.get("/api/queue")
    def get_queue() -> QueueView:
        """Return every job of the queue, in the order in which each was queued."""
        return queue.snapshot()

    @router.get("/api/jobs/{job}")
    def get_job(job: JobId) -> JobDetail:
        """Return the job's release: its checks, match, changes, and choice."""
        return _answered(lambda: queue.detail(job))

    @router.post("/api/queue", status_code=201)
    def post_queue(request: EnqueueRequest) -> EnqueueResult:
        """Queue a job for each release of web.folder that ``folders`` name.

        A folder whose job has not ended is skipped, and the others are queued. A
        ``release_id`` matches the one folder that it is given with against that
        release, as ``import --identify`` does; ``rerun`` runs every check again.
        """
        settings = services.settings.load()
        folder = web_folder(settings)
        with request_context(services, settings) as context:
            try:
                selection = select_releases(context, [folder], ())
            except UsageError as error:
                raise HTTPException(409, str(error)) from None
        releases = _chosen(selection.releases, request.folders)
        release_id = _release_id(queue, request)
        rerun = frozenset[str]() if request.rerun else None
        enqueued = _answered(lambda: queue.enqueue(releases, release_id, rerun))
        return EnqueueResult(
            jobs=[job.id for job in enqueued.jobs],
            skipped=[_folder_name(release) for release in enqueued.skipped],
        )

    @router.get("/api/queue/events", response_class=EventSourceResponse)
    async def get_events(
        last_event_id: Annotated[int | None, Header(ge=0)] = None,
    ) -> QueueEvents:
        """Stream the queue's version, its jobs' progress, and its log lines.

        A reconnecting page's Last-Event-ID, the number of log lines it has, sets
        the line from which the log resumes.
        """
        logged = 0 if last_event_id is None else last_event_id
        async for event in queue_events(queue, services.control, logged):
            yield event


def _lane_routes(router: APIRouter, services: Services) -> None:
    queue = services.queue

    @router.post("/api/queue/import", status_code=204, responses=REFUSED)
    def post_import(request: JobsRequest) -> None:
        """Queue each ready job of ``jobs`` for import, after those queued before."""
        _answered(lambda: queue.submit(request.jobs))

    @router.post("/api/queue/cancel", status_code=204, responses=REFUSED)
    def post_cancel(request: CancelRequest) -> None:
        """Cancel ``jobs``, or every job, that has not begun importing.

        The album that is importing finishes; the other jobs go on.
        """
        if request.all:
            queue.cancel_all()
        else:
            _answered(lambda: queue.cancel(request.jobs))

    @router.post("/api/queue/clear", status_code=204)
    def post_clear(request: Empty) -> None:
        """Remove the ended jobs from the queue."""
        del request
        queue.clear()

    @router.post("/api/queue/genres", status_code=204)
    def post_genres(request: GenreRequest) -> None:
        if not (genre := single_line(request.genre)):
            raise HTTPException(422, "a genre cannot be blank")
        queue.add_genre(genre)


def _job_routes(router: APIRouter, services: Services) -> None:
    queue = services.queue

    @router.post("/api/jobs/{job}/overrides", status_code=204, responses=REFUSED)
    def post_override(job: JobId, request: OverrideRequest) -> None:
        found = _job(queue, job)
        justification = _justification(
            found.view,
            request.check,
            enabled=request.enabled,
            text=request.justification,
        )
        _answered(
            lambda: queue.override(
                job, request.check, enabled=request.enabled, justification=justification
            )
        )

    @router.post("/api/jobs/{job}/identify", status_code=204, responses=REFUSED)
    def post_identify(job: JobId, request: IdentifyRequest) -> None:
        _ = _job(queue, job)
        sources = queue.session().sources
        answer = request.answer.strip()
        if not names_release(sources, answer):
            message = f"{answer} is no {sources.describe()} release ID"
            raise HTTPException(422, message)
        _answered(lambda: queue.identify(job, answer))

    @router.post("/api/jobs/{job}/rerun", status_code=204, responses=REFUSED)
    def post_rerun(job: JobId, request: RerunRequest) -> None:
        """Plan the job again from its folder as it is now.

        Each named check, every check when none is named, and each check that
        depends on one runs again, whatever is cached.
        """
        found = _job(queue, job)
        checks = frozenset(request.checks)
        known = {component.name for component in found.view.components}
        # A job that plans has no checks yet, and the queue refuses it with 409.
        unknown = sorted(checks - known) if known else []
        if unknown:
            raise HTTPException(422, f"no such check: {', '.join(unknown)}")
        _answered(lambda: queue.rerun(job, checks))

    @router.get("/api/jobs/{job}/manual")
    def get_manual(job: JobId) -> ManualSheet:
        sheets, audio = _manual(services, _job(queue, job).release)
        return ManualSheet(text=sheets.draft(sheets.release_id(audio), audio))

    @router.post("/api/jobs/{job}/manual", status_code=204, responses=REFUSED)
    def post_manual(job: JobId, request: ManualSheet) -> None:
        sheets, audio = _manual(services, _job(queue, job).release)
        if problems := sheets.problems(request.text, len(audio)):
            raise HTTPException(422, "\n".join(problems))
        release_id = sheets.release_id(audio)
        sheets.store(release_id, with_errors(request.text, ()))
        _answered(lambda: queue.identify(job, release_id))

    @router.put("/api/jobs/{job}/choice", status_code=204, responses=REFUSED)
    def put_choice(job: JobId, request: ChoiceRequest) -> None:
        """Set how the job's album is imported; the genres apply in their order."""
        _ = _job(queue, job)
        choice = Choice(
            single_line(request.category),
            _lines(request.genres),
            replace=request.replace,
        )
        _answered(lambda: queue.choose(job, choice))


def _batch_routes(router: APIRouter, services: Services) -> None:
    queue = services.queue

    @router.post("/api/queue/batch", status_code=204, responses=REFUSED)
    def post_batch(request: BatchRequest) -> None:
        """Change each listed job: its override, then its choice, as one change.

        Undo restores each listed job as it was before the change.
        """
        batch = _batch(queue, request)
        _answered(lambda: queue.batch(batch))

    @router.post("/api/queue/undo", status_code=204)
    def post_undo(request: Empty) -> None:
        """Restore each job of the last batch as it was before it."""
        del request
        _answered(queue.undo)


def _release_id(queue: ImportQueue, request: EnqueueRequest) -> str | None:
    """Return the request's release ID or URL; 422 for several folders or no ID."""
    if request.release_id is None:
        return None
    if len(request.folders) != 1:
        raise HTTPException(422, "a release ID matches one folder")
    sources = queue.session().sources
    answer = request.release_id.strip()
    if not names_release(sources, answer):
        message = f"{answer} is no {sources.describe()} release ID"
        raise HTTPException(422, message)
    return answer


def _answered[T](request: Callable[[], T]) -> T:
    """Return what ``request`` returns; a job it cannot find is 404, a conflict 409."""
    try:
        return request()
    except UnknownJobError:
        raise HTTPException(404, NO_JOB) from None
    except JobsRefusedError as error:
        refused = RefusedJobsView(kind=error.kind, names=list(error.names))
        raise HTTPException(409, refused.model_dump()) from None
    except JobConflictError as error:
        raise HTTPException(409, str(error)) from None


def _job(queue: ImportQueue, job_id: str) -> Job:
    return _answered(lambda: queue.job(job_id))


def _justification(view: ReleaseView, check: str, *, enabled: bool, text: str) -> str:
    """Return the justification of an override of ``check``; 422 when refused.

    A check's override needs a justification; completeness takes none.
    """
    component = next((c for c in view.components if c.name == check), None)
    if component is None or component.control == "none":
        raise HTTPException(422, f"{check} takes no override")
    justification = single_line(text)
    if component.control == "incomplete":
        return ""
    if enabled and not justification:
        raise HTTPException(422, "an override needs a justification")
    return justification


def _batch(queue: ImportQueue, request: BatchRequest) -> Batch:
    """Return the batch that ``request`` asks for; 422 when a job refuses it.

    A choice can change only on jobs that have one.
    """
    listed = _listed(queue, request.jobs)
    change = _choice_change(request)
    overrides = tuple(
        _batch_override(_listed(queue, override.jobs), override)
        for override in request.overrides
    )
    if not overrides and (change == ChoiceChange() or not listed):
        raise HTTPException(422, "the change changes nothing")
    unchosen = [view.name for _, view in listed if view.choice is None]
    if change != ChoiceChange() and unchosen:
        refused = RefusedJobsView(kind="no_choice", names=unchosen)
        raise HTTPException(422, refused.model_dump())
    if change != ChoiceChange() and not listed:
        raise HTTPException(422, "a change of the choice names no job")
    return Batch(tuple(job for job, _ in listed), overrides, change)


def _listed(queue: ImportQueue, ids: Sequence[str]) -> list[tuple[str, ReleaseView]]:
    """Return each job of ``ids`` and its view; 422 when the queue lacks one."""
    views: dict[str, ReleaseView] = {}
    for job in dict.fromkeys(ids):
        try:
            views[job] = queue.job(job).view
        except UnknownJobError:
            raise HTTPException(422, f"the queue has no job {job}") from None
    return list(views.items())


def _choice_change(request: BatchRequest) -> ChoiceChange:
    category = None if request.category is None else single_line(request.category)
    return ChoiceChange(
        category=category or None,
        add_genres=_lines(request.add_genres),
        remove_genres=_lines(request.remove_genres),
        replace=request.replace,
    )


def _batch_override(
    views: Sequence[tuple[str, ReleaseView]], override: BatchOverride
) -> CheckOverride:
    """Return an override of the batch, which each job must take; 422 if refused.

    Each job of a check's override gets the one justification.
    """
    justification = ""
    for _, view in views:
        try:
            justification = _justification(
                view,
                override.check,
                enabled=override.enabled,
                text=override.justification,
            )
        except HTTPException as error:
            raise HTTPException(422, f"{view.name}: {error.detail}") from None
    jobs = tuple(job for job, _ in views)
    return CheckOverride(override.check, override.enabled, justification, jobs)


def _lines(texts: Sequence[str]) -> tuple[str, ...]:
    """Return each of ``texts`` on one line, in order, without the blank ones."""
    return tuple(line for text in texts if (line := single_line(text)))


def _folder_name(release: Release) -> FolderName:
    return FolderName(id=release_key(release.path), name=name_label(release.path).text)


def _chosen(releases: Sequence[Release], ids: Sequence[str]) -> list[Release]:
    by_id = {release_key(release.path): release for release in releases}
    unknown = [release_id for release_id in ids if release_id not in by_id]
    if unknown:
        raise HTTPException(
            422, f"no current release of web.folder: {', '.join(unknown)}"
        )
    return [by_id[release_id] for release_id in dict.fromkeys(ids)]


def _manual(
    services: Services, release: Release
) -> tuple[BeetsManualSheets, list[Path]]:
    if MANUAL not in services.queue.session().sources.enabled:
        raise HTTPException(409, "beets did not load the manual source")
    settings = services.settings.load()
    with request_context(services, settings) as context:
        sheets = BeetsManualSheets(context.dirs.manual_releases)
    return sheets, release.audio(settings.check.audio_extensions)
