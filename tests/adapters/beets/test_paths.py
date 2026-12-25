from typing import TYPE_CHECKING

import pytest
from beets import config

from beets_manager.adapters.beets.paths import (
    TemplateSegment,
    default_path_segments,
    template_segments,
)
from beets_manager.core.library.backend import PathSegment
from beets_manager.core.lookup.sources import Sources
from tests.audio import write_flac
from tests.plugins.fakesource import FakeCatalog, FakeRelease, FakeTrack
from tests.sources import NO_GROUPS, TEST_SOURCES

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from beets_manager.core.library.backend import ChosenFile, FieldValue
    from tests.beets_env import BeetsEnv

DRUMMING = FakeRelease(
    album_id="rel-drumming",
    artist="Steve Reich",
    album="Drumming",
    year=1974,
    tracks=[FakeTrack(title="Part I", medium_index=1)],
)
NO_NAMES = frozenset[str]()


def _segment(
    source: str,
    fields: set[str],
    functions: frozenset[str] = NO_NAMES,
    *,
    analysable: bool = True,
) -> TemplateSegment:
    return TemplateSegment(source, frozenset(fields), functions, analysable=analysable)


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        (
            "$albumartist/$album%aunique{}/$track $title",
            (
                _segment("$albumartist", {"albumartist"}),
                _segment("$album%aunique{}", {"album"}, frozenset({"aunique"})),
                _segment("$track $title", {"track", "title"}),
            ),
        ),
        (
            "$albumartist/$album%if{$years, ($years)}/$title",
            (
                _segment("$albumartist", {"albumartist"}),
                _segment(
                    "$album%if{$years, ($years)}", {"album", "years"}, frozenset({"if"})
                ),
                _segment("$title", {"title"}),
            ),
        ),
        (
            "%if{$a,x/y}/$title",
            (
                _segment("%if{$a,x/y}", {"a"}, frozenset({"if"}), analysable=False),
                _segment("$title", {"title"}),
            ),
        ),
    ],
    ids=["functions-by-segment", "nested-fields", "separator-in-a-call"],
)
def test_a_template_s_segments_name_their_fields_and_functions(
    template: str, expected: tuple[TemplateSegment, ...]
) -> None:
    assert template_segments(template) == expected


def _chosen(
    env: BeetsEnv, tmp_path: Path, fields: Mapping[str, FieldValue]
) -> tuple[ChosenFile, ...]:
    env.write_releases(FakeCatalog(releases=[DRUMMING]))
    track = tmp_path / "downloads" / "01.flac"
    write_flac(track, {"TITLE": "Part I", "ARTIST": "Steve Reich", "ALBUM": "Drumming"})
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    library, matcher = env.runtime.open_scratch(
        scratch, Sources.of(TEST_SOURCES), NO_GROUPS
    )
    env.owns(library)
    _ = matcher.match([track], "rel-drumming")
    return matcher.chosen(matcher.destinations(matcher.preview(), None), fields, None)


def test_an_unknown_field_inside_if_keeps_its_segment_pending(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    config["paths"]["default"].set(
        "$albumartist/$album%if{$nosuchfield, ($nosuchfield)}/$track $title"
    )
    segments = _chosen(beets_env, tmp_path, {})[0].segments
    assert segments == (
        PathSegment("Steve Reich", pending=False, waiting_on=()),
        PathSegment(
            "$album%if{$nosuchfield, ($nosuchfield)}",
            pending=True,
            waiting_on=("nosuchfield",),
        ),
        PathSegment("01 Part I.flac", pending=False, waiting_on=()),
    )


@pytest.mark.usefixtures("beets_env")
def test_the_default_segments_are_pending() -> None:
    config["paths"]["default"].set("$albumartist/$album%aunique{}/$track $title")
    assert default_path_segments() == (
        PathSegment("$albumartist", pending=True, waiting_on=("albumartist",)),
        PathSegment("$album%aunique{}", pending=True, waiting_on=("album", "aunique")),
        PathSegment("$track $title", pending=True, waiting_on=("title", "track")),
    )


def test_a_query_keyed_format_is_selected_as_beets_selects_it(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    config["paths"].set(
        {"default": "$albumartist/$album/$title", "category:Jazz": "Jazz/$album/$title"}
    )
    jazz = _chosen(beets_env, tmp_path, {"category": "Jazz"})[0]
    assert ([segment.text for segment in jazz.segments], str(jazz.destination)) == (
        ["Jazz", "Drumming", "Part I.flac"],
        "Jazz/Drumming/Part I.flac",
    )
