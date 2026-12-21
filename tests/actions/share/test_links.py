from pathlib import Path

import pytest

from beets_manager.actions.share.links import link_name
from beets_manager.common.errors import ShareError


@pytest.mark.parametrize(
    ("album", "expected"),
    [
        ("/lib/The Godz/Contact High (1966)", "The Godz/Contact High (1966)"),
        ("/lib/Artist", "Artist"),
    ],
)
def test_link_names(album: str, expected: str) -> None:
    assert link_name(Path(album), Path("/lib")) == Path(expected)


@pytest.mark.parametrize("album", ["/elsewhere/A/B", "/lib"])
def test_link_name_refuses_albums_outside_the_library(album: str) -> None:
    with pytest.raises(ShareError):
        _ = link_name(Path(album), Path("/lib"))
