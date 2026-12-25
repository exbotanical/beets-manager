import os
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, HTTPException
from fastapi import Path as PathParam
from music_manager_runtime.errors import UsageError

from beets_manager.common.files import file_extension
from beets_manager.common.text import label
from beets_manager.core.plan.component import Result
from beets_manager.core.plan.components.lookups import LibraryResult, MatchResult
from beets_manager.core.plan.plan import Plan, Skipped, judge, skip_none
from beets_manager.core.releases.release import DISC_FOLDER
from beets_manager.interfaces.web.candidates import candidate_view
from beets_manager.interfaces.web.contexts import request_context
from beets_manager.interfaces.web.labels import RELEASE_ID, name_label, release_key
from beets_manager.interfaces.web.models import (
    CachedMatchView,
    FileKind,
    FolderDetail,
    FolderFileView,
    FolderList,
    FolderRow,
    FolderState,
    ReasonView,
)
from beets_manager.interfaces.web.outcomes import loss_view, reason_view
from beets_manager.interfaces.web.plan_cache import PlanCache
from beets_manager.interfaces.web.queue.views import component_views, verdict_reason
from beets_manager.workflows.console import render
from beets_manager.workflows.plan import release_scanner, select_releases

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.core.config.model import CheckSettings, Settings
    from beets_manager.interfaces.web.services import Services
    from beets_manager.workflows.context import AppContext

NO_FOLDER = "web.folder is not set; set it in Settings"
NO_LISTED_FOLDER = "web.folder lists no such folder"
# The states that render.plan_state names.
_STATES: dict[str, FolderState] = {
    "accepted": "accepted",
    "failed": "failed",
    "stale": "stale",
    "pending": "pending",
}


@dataclass(frozen=True, slots=True)
class _Listed:
    """A folder of web.folder: its row, and its cached plan when it has one."""

    path: Path
    row: FolderRow
    plan: Plan | None


def web_folder(settings: Settings) -> Path:
    """Return the folder whose releases the home view lists; 409 when unset."""
    folder = settings.web.folder
    if folder is None:
        raise HTTPException(409, NO_FOLDER)
    return folder


def folders_router(services: Services) -> APIRouter:
    router = APIRouter()
    plans = PlanCache()

    @router.get("/api/folders")
    def get_folders() -> FolderList:
        """List the releases of web.folder and the state of each plan in the cache.

        Nothing runs: a release without a cached result is pending.
        """
        settings = services.settings.load()
        folder = web_folder(settings)
        with request_context(services, settings) as context:
            listed = _listed(context, folder, plans)
        return FolderList(folder=label(folder), rows=[entry.row for entry in listed])

    @router.get("/api/folders/{folder}")
    def get_folder(
        folder: Annotated[str, PathParam(pattern=RELEASE_ID)],
    ) -> FolderDetail:
        """Return a folder of web.folder by its ID: its files and its cached plan.

        Nothing runs; a folder that web.folder does not list is 404.
        """
        settings = services.settings.load()
        root = web_folder(settings)
        with request_context(services, settings) as context:
            found = next(
                (e for e in _listed(context, root, plans) if e.row.id == folder), None
            )
            if found is None:
                raise HTTPException(404, NO_LISTED_FOLDER)
            files = _files(context, found)
        return _detail(found, files, settings.check)

    return router


def _listed(context: AppContext, folder: Path, cache: PlanCache) -> list[_Listed]:
    """Return every folder of ``folder``, in the order of its name's bytes."""
    try:
        selection = select_releases(context, [folder], ())
    except UsageError as error:
        raise HTTPException(409, str(error)) from None
    plans = cache.plans(context, selection.releases)
    listed = [
        *(
            _Listed(p.path, _skipped_row(p), None)
            for p in plans
            if isinstance(p, Skipped)
        ),
        *(
            _Listed(p.release.path, _plan_row(p), p)
            for p in plans
            if not isinstance(p, Skipped)
        ),
        *(
            _Listed(r.path, _row(r.path, "rejected", reason_view(r.reason)), None)
            for r in selection.rejected
        ),
    ]
    listed.sort(key=lambda entry: os.fsencode(entry.path))
    return listed


def _files(context: AppContext, listed: _Listed) -> Sequence[ScannedFile]:
    """Return the files of a listed folder: its plan's, or as a scan finds them now."""
    if listed.plan is not None:
        return listed.plan.release.files
    try:
        return release_scanner(context).files(listed.path)
    except OSError, UsageError:
        return ()


def _detail(
    listed: _Listed, files: Sequence[ScannedFile], check: CheckSettings
) -> FolderDetail:
    row = listed.row
    plan = listed.plan
    views = [_file_view(listed.path, scanned, check) for scanned in files]
    folders = {PurePosixPath(view.path).parts[0] for view in views if "/" in view.path}
    return FolderDetail(
        id=row.id,
        name=row.name,
        not_utf8=row.not_utf8,
        raw_name=row.raw_name,
        path=label(listed.path),
        state=row.state,
        reason=row.reason,
        files=views,
        discs=sorted(name for name in folders if DISC_FOLDER.match(name)),
        total_bytes=sum(view.size for view in views),
        cached=plan is not None
        and any(isinstance(state, Result) for state in plan.states.values()),
        components=[]
        if plan is None
        else component_views(judge(plan, skipping=skip_none), {}),
        match=None if plan is None else _cached_match(plan),
    )


def _file_view(
    folder: Path, scanned: ScannedFile, check: CheckSettings
) -> FolderFileView:
    return FolderFileView(
        path=label(scanned.path.relative_to(folder)),
        size=scanned.stamp.size,
        kind=_kind(scanned.path, check),
    )


def _kind(path: Path, check: CheckSettings) -> FileKind:
    extension = file_extension(path)
    if extension in check.audio_extensions:
        return "audio"
    if extension in check.image_extensions:
        return "image"
    return "note" if extension in check.note_extensions else "other"


def _cached_match(plan: Plan) -> CachedMatchView | None:
    match = plan.result(MatchResult)
    if match is None or match.best is None:
        return None
    placed = plan.result(LibraryResult)
    files = () if placed is None else placed.files
    destination = files[0].destination.parent if files else None
    return CachedMatchView(
        candidate=candidate_view(match.best),
        destination=None if destination is None else label(destination),
    )


def _plan_row(plan: Plan) -> FolderRow:
    state = _STATES[render.plan_state(plan)]
    verdict = judge(plan, skipping=skip_none)
    reason = verdict_reason(verdict) if state == "failed" else None
    return _row(plan.release.path, state, reason)


def _skipped_row(skipped: Skipped) -> FolderRow:
    return _row(skipped.path, "skipped", loss_view(skipped.reason))


def _row(path: Path, state: FolderState, reason: ReasonView | None) -> FolderRow:
    name = name_label(path)
    return FolderRow(
        id=release_key(path),
        name=name.text,
        not_utf8=name.not_utf8,
        raw_name=name.raw,
        state=state,
        reason=reason,
    )
