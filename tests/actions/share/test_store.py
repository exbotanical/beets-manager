from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from beets_manager.actions.share.rules import AlbumRule, ArtistRule, PathRule, QueryRule
from beets_manager.actions.share.store import RuleStore
from beets_manager.common.errors import RuleError

if TYPE_CHECKING:
    from beets_manager.actions.share.rules import ShareRule

EDITED = """\
# Shared with the Soulseek network.

[[rule]]
# The whole discography.
kind = "artist"
artist = "Nurse With Wound"
"""


def test_roundtrip_keeps_comments(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "share.toml")
    _ = store.path.write_text(EDITED)
    live = QueryRule(query="album::(?i)live", exclude=True)
    store.add(live)
    store.add(AlbumRule(album="Contact High", artist="The Godz"))
    removed = store.remove(AlbumRule(album="Contact High", artist="The Godz"))
    text = store.path.read_text()
    assert (
        removed,
        store.load(),
        text.startswith(EDITED),
        "# The whole discography." in text,
    ) == (1, (ArtistRule(artist="Nurse With Wound"), live), True, True)


def test_add_creates_the_file(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "data/share.toml")
    store.add(ArtistRule(artist="A"))
    assert (store.load(), store.path.read_text().startswith("# Albums to share.")) == (
        (ArtistRule(artist="A"),),
        True,
    )


def test_remove_without_a_match_keeps_the_file(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "share.toml")
    _ = store.path.write_text(EDITED)
    assert (store.remove(ArtistRule(artist="B")), store.path.read_text()) == (0, EDITED)


@pytest.mark.parametrize(
    "text",
    [
        "[[rule]\n",
        '[[rule]]\nkind = "genre"\ngenre = "Drone"\n',
        '[[rule]]\nkind = "artist"\nartist = ""\n',
        '[[rule]]\nkind = "artist"\nartist = "A"\nunknown = 1\n',
        "rule = 1\n",
        "other = 1\n",
    ],
)
def test_invalid_files_are_rule_errors(tmp_path: Path, text: str) -> None:
    store = RuleStore(tmp_path / "share.toml")
    _ = store.path.write_text(text)
    with pytest.raises(RuleError):
        _ = store.load()


def test_add_refuses_a_rule_key_that_is_not_a_table_array(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "share.toml")
    _ = store.path.write_text("rule = []\n")
    with pytest.raises(RuleError):
        store.add(ArtistRule(artist="A"))


@pytest.mark.parametrize(
    ("rule", "described"),
    [
        (ArtistRule(artist="Nurse With Wound"), "--artist 'Nurse With Wound'"),
        (AlbumRule(album="Live"), "--album Live"),
        (AlbumRule(album="Live", artist="A"), "--artist A --album Live"),
        (PathRule(path=Path("/lib/A")), "--path /lib/A"),
        (
            QueryRule(query="album::(?i)live", exclude=True),
            "--exclude --query 'album::(?i)live'",
        ),
    ],
)
def test_describe_gives_the_options_that_build_the_rule(
    rule: ShareRule, described: str
) -> None:
    assert rule.describe() == described
