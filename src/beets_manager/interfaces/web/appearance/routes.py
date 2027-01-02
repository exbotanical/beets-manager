from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Response

from beets_manager.interfaces.web.appearance.selection import (
    AppearanceMode,
    selected_theme,
)
from beets_manager.interfaces.web.appearance.stylesheet import theme_css
from beets_manager.interfaces.web.appearance.theme import (
    Theme,
    applied_theme,
    load_themes,
)
from beets_manager.interfaces.web.models import (
    AppearanceUpdate,
    AppearanceView,
    ThemeView,
)

if TYPE_CHECKING:
    from beets_manager.interfaces.web.appearance.theme import InvalidTheme
    from beets_manager.interfaces.web.services import Services

THEME_CSS = "/api/appearance/theme.css"
CSS_MEDIA_TYPE = "text/css"
UNKNOWN_THEME = "no theme has that ID"


@dataclass(frozen=True, slots=True)
class _Appearance:
    themes: list[Theme | InvalidTheme]
    applied: Theme
    mode: AppearanceMode


def appearance_router(services: Services) -> APIRouter:
    router = APIRouter()

    @router.get("/api/appearance")
    def get_appearance() -> AppearanceView:
        """Return the theme that applies, the mode, and every theme, the default first.

        The selection file's theme wins over appearance.theme; a selected theme that
        is missing or invalid gives way to the default theme.
        """
        return _view(_appearance(services))

    @router.put("/api/appearance")
    def put_appearance(request: AppearanceUpdate) -> AppearanceView:
        """Select a theme, a mode, or both, in the selection file.

        A theme that no file defines, or that is invalid, is refused with 422.
        """
        if request.theme is not None:
            _check_selectable(_appearance(services).themes, request.theme)
        services.selection.write(request.theme, request.mode)
        return _view(_appearance(services))

    @router.get(
        THEME_CSS,
        response_class=Response,
        responses={200: {"content": {CSS_MEDIA_TYPE: {}}}},
    )
    def get_theme_css() -> Response:
        """Return the applied theme as CSS custom properties of the root element."""
        css = theme_css(_appearance(services).applied)
        return Response(css, media_type=CSS_MEDIA_TYPE)

    return router


def _appearance(services: Services) -> _Appearance:
    settings = services.settings.load().appearance
    themes = load_themes(settings.themes_dir or services.themes)
    selection = services.selection.read()
    applied = applied_theme(themes, selected_theme(selection, settings.theme))
    return _Appearance(themes, applied, selection.mode or AppearanceMode.SYSTEM)


def _check_selectable(themes: list[Theme | InvalidTheme], theme_id: str) -> None:
    found = next((theme for theme in themes if theme.id == theme_id), None)
    if found is None:
        raise HTTPException(422, UNKNOWN_THEME)
    if not isinstance(found, Theme):
        raise HTTPException(422, f"the theme {theme_id} is invalid: {found.error}")


def _view(appearance: _Appearance) -> AppearanceView:
    return AppearanceView(
        theme=appearance.applied.id,
        mode=appearance.mode,
        themes=[_theme_view(theme) for theme in appearance.themes],
    )


def _theme_view(theme: Theme | InvalidTheme) -> ThemeView:
    if isinstance(theme, Theme):
        return ThemeView(
            id=theme.id,
            name=theme.name,
            appearances=theme.appearances,
            valid=True,
            error=None,
            warnings=list(theme.warnings),
        )
    return ThemeView(
        id=theme.id,
        name=theme.id,
        appearances=[],
        valid=False,
        error=theme.error,
        warnings=[],
    )
