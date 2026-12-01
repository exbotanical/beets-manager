import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from beets_manager.errors import PlanError
from beets_manager.importing.plan import (
    ImportPlan,
    ManifestEntry,
    PlanStore,
    Proposed,
)
from beets_manager.library.backend import Candidate, PlannedFile

if TYPE_CHECKING:
    from collections.abc import Callable

FOLDER = Path("/downloads/one")


def plan(text: str = "100% $5 {x}") -> ImportPlan:
    return ImportPlan(
        plan_id="p1",
        folder=FOLDER,
        release_id="rel-one",
        match=Candidate(
            release_id="rel-one",
            artist=text,
            album=text,
            year=None,
            source="MusicBrainz",
            tracks=1,
            similarity=0.5,
        ),
        manifest=(ManifestEntry(path=Path("01.flac"), sha256="ab" * 32, size=3),),
        tracks=1,
        destination=Path("music_archive/A/B"),
        files=(
            PlannedFile(
                source=FOLDER / "01.flac", destination=Path("music_archive/A/B/01.flac")
            ),
        ),
        category=Proposed(value=text, source=text),
        genres=(
            Proposed(value=text, source="tags"),
            Proposed(value="Drone", source=""),
        ),
        missing=1,
        missing_note=f"missing 1 of 2: #2 {text}",
    )


@given(st.text())
def test_roundtrip_literal(text: str) -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = PlanStore(Path(directory))
        store.save(plan(text))
        assert store.load(FOLDER) == plan(text)


def _wrong_field(path: Path) -> None:
    _ = path.write_text(path.read_text().replace('"tracks"', '"track_count"'))


def _wrong_schema(path: Path) -> None:
    _ = path.write_text(
        path.read_text().replace('"schema_version": 3', '"schema_version": 4')
    )


def _torn(path: Path) -> None:
    _ = path.write_text(path.read_text()[:40])


@pytest.mark.parametrize("damage", [_wrong_field, _wrong_schema, _torn, Path.unlink])
def test_a_plan_that_fails_validation_is_a_plan_error(
    tmp_path: Path, damage: Callable[[Path], None]
) -> None:
    store = PlanStore(tmp_path)
    store.save(plan())
    damage(store.path(FOLDER))
    with pytest.raises(PlanError):
        _ = store.load(FOLDER)


def test_remove_deletes_the_plan_once(tmp_path: Path) -> None:
    store = PlanStore(tmp_path)
    store.save(plan())
    store.remove(FOLDER)
    store.remove(FOLDER)
    assert list(tmp_path.iterdir()) == []
