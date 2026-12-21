from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Header, HTTPException
from fastapi.sse import EventSourceResponse
from music_manager_runtime.errors import UsageError

from beets_manager.actions.import_.sheet import with_errors
from beets_manager.adapters.beets.manual import BeetsManualSheets
from beets_manager.core.checks.overrides import single_line
from beets_manager.core.lookup.sources import MANUAL
from beets_manager.interfaces.web.contexts import request_context
from beets_manager.interfaces.web.events import RunEvents, run_events
from beets_manager.interfaces.web.folders import web_folder
from beets_manager.interfaces.web.labels import release_key
from beets_manager.interfaces.web.models import (
    BatchOverride,
    BatchRequest,
    ChoiceRequest,
    Empty,
    GenreRequest,
    IdentifyRequest,
    ManualSheet,
    OverrideRequest,
    Phase,
    ReleaseView,
    RunView,
    StartRun,
)
from beets_manager.interfaces.web.run.manager import RunActiveError
from beets_manager.interfaces.web.run.state import (
    AddGenre,
    Batch,
    Cancel,
    CheckOverride,
    ChoiceChange,
    Choose,
    Identify,
    Override,
    Submit,
    Undo,
)
from beets_manager.workflows.identify import names_release
from beets_manager.workflows.plan import select_releases

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from beets_manager.core.lookup.sources import Sources
    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.run.manager import Run
    from beets_manager.interfaces.web.services import Services

NO_RUN = "no run has started"
UNKNOWN_RELEASE = "the run has no such release"
STOPPABLE = frozenset({Phase.PLANNING, Phase.APPLYING})


def runs_router(services: Services) -> APIRouter:
    router = APIRouter()
    _lifecycle_routes(router, services)
    _release_routes(router, services)
    _run_routes(router, services)
    _batch_routes(router, services)
    return router


def _current(services: Services) -> Run:
    run = services.runs.current()
    if run is None:
        raise HTTPException(404, NO_RUN)
    return run


def _reviewing(services: Services) -> Run:
    run = _current(services)
    if run.phase is not Phase.REVIEWING:
        raise HTTPException(409, f"the run is {run.phase}, not reviewing")
    return run


def _reviewed_release(services: Services, release: str) -> tuple[Run, Release]:
    run = _reviewing(services)
    found = run.state.releases.get(release)
    if found is None:
        raise HTTPException(404, UNKNOWN_RELEASE)
    return run, found


def _lifecycle_routes(router: APIRouter, services: Services) -> None:
    @router.post("/api/runs", status_code=201)
    def post_runs(request: StartRun) -> RunView:
        """Start a run that plans the releases of web.folder that ``releases`` name."""
        settings = services.settings.load()
        folder = web_folder(settings)
        with request_context(services, settings) as context:
            try:
                selection = select_releases(context, [folder], ())
            except UsageError as error:
                raise HTTPException(409, str(error)) from None
        releases = _chosen(selection.releases, request.releases)
        try:
            run = services.runs.start(releases, settings, services.run_dependencies)
        except RunActiveError as error:
            raise HTTPException(409, str(error)) from None
        return run.state.snapshot()[1]

    @router.get("/api/run")
    def get_run() -> RunView:
        return _current(services).state.snapshot()[1]


def _release_routes(router: APIRouter, services: Services) -> None:
    @router.post("/api/run/releases/{release}/overrides", status_code=202)
    def post_override(release: str, request: OverrideRequest) -> None:
        run, _ = _reviewed_release(services, release)
        run.send(_override(run, release, request))

    @router.post("/api/run/releases/{release}/identify", status_code=202)
    def post_identify(release: str, request: IdentifyRequest) -> None:
        run, _ = _reviewed_release(services, release)
        sources = _sources(run)
        answer = request.answer.strip()
        if not names_release(sources, answer):
            message = f"{answer} is no {sources.describe()} release ID"
            raise HTTPException(422, message)
        run.send(Identify(release, answer))

    @router.get("/api/run/releases/{release}/manual")
    def get_manual(release: str) -> ManualSheet:
        run, found = _reviewed_release(services, release)
        sheets, audio = _manual(services, run, found)
        return ManualSheet(text=sheets.draft(sheets.release_id(audio), audio))

    @router.post("/api/run/releases/{release}/manual", status_code=202)
    def post_manual(release: str, request: ManualSheet) -> None:
        run, found = _reviewed_release(services, release)
        sheets, audio = _manual(services, run, found)
        if problems := sheets.problems(request.text, len(audio)):
            raise HTTPException(422, "\n".join(problems))
        release_id = sheets.release_id(audio)
        sheets.store(release_id, with_errors(request.text, ()))
        run.send(Identify(release, release_id))

    @router.put("/api/run/releases/{release}/choice", status_code=202)
    def put_choice(release: str, request: ChoiceRequest) -> None:
        run, _ = _reviewed_release(services, release)
        genres = _lines(request.genres)
        category = single_line(request.category)
        run.send(
            Choose(
                release,
                category,
                genres,
                replace=request.replace,
                include=request.include,
            )
        )


def _run_routes(router: APIRouter, services: Services) -> None:
    @router.post("/api/run/genres", status_code=202)
    def post_genres(request: GenreRequest) -> None:
        run = _reviewing(services)
        if not (genre := single_line(request.genre)):
            raise HTTPException(422, "a genre cannot be blank")
        run.send(AddGenre(genre))

    @router.post("/api/run/submit", status_code=202)
    def post_submit(request: Empty) -> None:
        del request
        _reviewing(services).send(Submit())

    @router.post("/api/run/cancel", status_code=202)
    def post_cancel(request: Empty) -> None:
        del request
        _reviewing(services).send(Cancel())

    @router.post("/api/run/stop", status_code=202)
    def post_stop(request: Empty) -> None:
        """Have the run finish the work in progress; a second stop aborts it."""
        del request
        run = _current(services)
        if run.phase not in STOPPABLE:
            raise HTTPException(
                409, f"the run is {run.phase}; only planning and applying stop"
            )
        services.runs.stop()

    @router.get("/api/run/events", response_class=EventSourceResponse)
    async def get_events(
        last_event_id: Annotated[int | None, Header(ge=0)] = None,
    ) -> RunEvents:
        """Stream the run's state version, progress, and log lines until it ends.

        A reconnecting page's Last-Event-ID, the number of log lines it has, sets
        the line from which the log resumes.
        """
        run = _current(services)
        logged = 0 if last_event_id is None else last_event_id
        async for event in run_events(run.channels, services.control, logged):
            yield event


def _batch_routes(router: APIRouter, services: Services) -> None:
    @router.post("/api/run/batch", status_code=202)
    def post_batch(request: BatchRequest) -> None:
        """Change each listed release: its override, then its choice, as one change.

        Undo restores each listed release as it was before the change.
        """
        run = _reviewing(services)
        run.send(_batch(run, request))

    @router.post("/api/run/undo", status_code=202)
    def post_undo(request: Empty) -> None:
        """Restore each release of the last batch as it was before it."""
        del request
        run = _reviewing(services)
        if run.state.snapshot()[1].undo is None:
            raise HTTPException(409, "no batch to undo")
        run.send(Undo())


def _override(run: Run, release: str, request: OverrideRequest) -> Override:
    """Return the override that ``request`` asks for, if the component takes it."""
    view = next(r for r in run.state.snapshot()[1].releases if r.id == release)
    justification = _justification(
        view, request.check, enabled=request.enabled, text=request.justification
    )
    return Override(release, request.check, request.enabled, justification)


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


def _batch(run: Run, request: BatchRequest) -> Batch:
    """Return the batch that ``request`` asks for; 422 when a release refuses it.

    A choice can change only on releases that have one.
    """
    views = {view.id: view for view in run.state.snapshot()[1].releases}
    listed = _listed(views, request.releases)
    change = _choice_change(request)
    overrides = tuple(
        _batch_override(_listed(views, override.releases), override)
        for override in request.overrides
    )
    if not overrides and (change == ChoiceChange() or not listed):
        raise HTTPException(422, "the change changes nothing")
    unchosen = [view.name for view in listed if view.choice is None]
    if change != ChoiceChange() and unchosen:
        message = f"no category or genres to change: {', '.join(unchosen)}"
        raise HTTPException(422, message)
    if change != ChoiceChange() and not listed:
        raise HTTPException(422, "a change of the choice names no release")
    return Batch(tuple(view.id for view in listed), overrides, change)


def _listed(views: Mapping[str, ReleaseView], ids: Sequence[str]) -> list[ReleaseView]:
    unknown = [release_id for release_id in ids if release_id not in views]
    if unknown:
        raise HTTPException(422, f"the run has no release {', '.join(unknown)}")
    return [views[release_id] for release_id in dict.fromkeys(ids)]


def _choice_change(request: BatchRequest) -> ChoiceChange:
    category = None if request.category is None else single_line(request.category)
    return ChoiceChange(
        category=category or None,
        add_genres=_lines(request.add_genres),
        remove_genres=_lines(request.remove_genres),
        replace=request.replace,
        include=request.include,
    )


def _batch_override(
    views: Sequence[ReleaseView], override: BatchOverride
) -> CheckOverride:
    """Return an override of the batch, which each release must take; 422 if refused.

    Each release of a check's override gets the one justification.
    """
    justification = ""
    for view in views:
        try:
            justification = _justification(
                view,
                override.check,
                enabled=override.enabled,
                text=override.justification,
            )
        except HTTPException as error:
            raise HTTPException(422, f"{view.name}: {error.detail}") from None
    releases = tuple(view.id for view in views)
    return CheckOverride(override.check, override.enabled, justification, releases)


def _lines(texts: Sequence[str]) -> tuple[str, ...]:
    """Return each of ``texts`` on one line, without the blank ones."""
    return tuple(line for text in texts if (line := single_line(text)))


def _chosen(releases: Sequence[Release], ids: Sequence[str]) -> list[Release]:
    by_id = {release_key(release.path): release for release in releases}
    unknown = [release_id for release_id in ids if release_id not in by_id]
    if unknown:
        raise HTTPException(
            422, f"no current release of web.folder: {', '.join(unknown)}"
        )
    return [by_id[release_id] for release_id in dict.fromkeys(ids)]


def _sources(run: Run) -> Sources:
    sources = run.state.sources
    if sources is None:
        raise HTTPException(409, "the run has not started beets yet")
    return sources


def _manual(
    services: Services, run: Run, release: Release
) -> tuple[BeetsManualSheets, list[Path]]:
    if MANUAL not in _sources(run).enabled:
        raise HTTPException(409, "beets did not load the manual source")
    settings = services.settings.load()
    with request_context(services, settings) as context:
        sheets = BeetsManualSheets(context.dirs.manual_releases)
    return sheets, release.audio(settings.check.audio_extensions)
