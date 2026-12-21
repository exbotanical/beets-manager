from typing import TYPE_CHECKING

from beets import config

if TYPE_CHECKING:
    from collections.abc import Iterable

    from confuse import ConfigView

type OverlayValue = str | int | float | bool | tuple[str, ...]


def config_view(keys: Iterable[str]) -> ConfigView:
    """Return the view of beets' configuration at the dotted path ``keys``."""
    view: ConfigView = config
    for key in keys:
        view = view[key]
    return view
