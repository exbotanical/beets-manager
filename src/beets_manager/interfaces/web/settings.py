from contextlib import closing
from typing import TYPE_CHECKING

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse
from music_manager_runtime.errors import ConfigError

from beets_manager.core.albums.vocabulary import Vocabulary
from beets_manager.core.config.model import Settings
from beets_manager.core.config.store import (
    InvalidSettingsError,
    SettingEdit,
    SettingProblem,
)
from beets_manager.interfaces.web.models import (
    AppearanceView,
    Empty,
    PrimedGenres,
    SettingProblemView,
    SettingsRefused,
    SettingsSaved,
    SettingsUpdate,
    SettingsView,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets_manager.interfaces.web.services import Services

RESTART_WITH_JOBS = (
    "a change to [beets] or [lookup] restarts the server, which would cancel the"
    " queue's jobs; save it once every job has ended"
)


def settings_router(services: Services) -> APIRouter:
    router = APIRouter()
    store = services.settings

    @router.get("/api/settings")
    def get_settings() -> SettingsView:
        """Return the schema of config.toml, the effective values, and the user's."""
        effective, user = store.raw()
        schema = Settings.model_json_schema(by_alias=True)
        return SettingsView(settings_schema=schema, effective=effective, user=user)

    @router.get("/api/appearance")
    def get_appearance() -> AppearanceView:
        """Return the web app's theme and appearance from config.toml."""
        web = store.load().web
        return AppearanceView(theme=web.theme, appearance=web.appearance)

    @router.put(
        "/api/settings",
        response_model=SettingsSaved,
        responses={422: {"model": SettingsRefused}},
    )
    def put_settings(
        request: SettingsUpdate, tasks: BackgroundTasks
    ) -> SettingsSaved | JSONResponse:
        """Save the edits; a change to [beets] or [lookup] restarts the server.

        Invalid settings are refused with each validation error at its key.
        """
        edits = [SettingEdit(tuple(edit.path), edit.value) for edit in request.edits]
        try:
            before, after = store.preview(edits)
            restart = before.beets != after.beets or before.lookup != after.lookup
            if restart and services.queue.busy():
                raise HTTPException(409, RESTART_WITH_JOBS)
            _ = store.edit(edits)
        except InvalidSettingsError as error:
            return _refused(str(error), error.problems)
        except ConfigError as error:
            return _refused(str(error), ())
        if restart:
            tasks.add_task(services.control.restart)
        return SettingsSaved(restart=restart)

    @router.post("/api/settings/known-genres")
    def post_known_genres(request: Empty) -> PrimedGenres:
        """Add the genres of the library's albums to the known genres."""
        del request
        names = store.load().vocabulary
        with closing(services.runtime.open_library()) as library:
            albums = library.albums()
        vocabulary = Vocabulary.of(albums, names.category_names, names.denied_genres)
        try:
            added = store.add_known_genres(sorted(vocabulary.spellings.values()))
        except ConfigError as error:
            raise HTTPException(422, str(error)) from None
        return PrimedGenres(added=list(added))

    return router


def _refused(detail: str, problems: Sequence[SettingProblem]) -> JSONResponse:
    views = [SettingProblemView(path=list(p.path), message=p.message) for p in problems]
    refused = SettingsRefused(detail=detail, problems=views)
    return JSONResponse(refused.model_dump(mode="json"), 422)
