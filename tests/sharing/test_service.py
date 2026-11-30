from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import MissingToolError
from music_manager_runtime.scan import PathPatterns

from beets_manager.errors import LinkCollisionError, RuleError, RulesMissingError
from beets_manager.sharing.rules import AlbumRule, ArtistRule, PathRule, QueryRule
from tests.sharing.scenario import FakeChecker, Scenario

if TYPE_CHECKING:
    from beets_manager.sharing.rules import ShareRule

NO_SKIP = PathPatterns(())
GODZ = QueryRule(query="albumartist:Godz album::^Contact")
FLAGGED = ArtistRule(artist="Flagged")


def test_dry_run_changes_nothing_and_checks_nothing(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    service = scenario.service(dry_run=True)
    report = service.apply(service.plan([FLAGGED, GODZ]), NO_SKIP)
    assert (
        scenario.share.exists(),
        report.checked,
        report.blocked,
        scenario.emitted,
    ) == (False, 0, False, ["+ Flagged/Video (2001)", "+ The Godz/Contact High (1966)"])


def test_missing_rules_file(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    with pytest.raises(RulesMissingError):
        _ = scenario.service().rules()
    assert scenario.share.exists() is False


def test_rejected_query(tmp_path: Path) -> None:
    with pytest.raises(RuleError):
        _ = Scenario(tmp_path).service().plan([QueryRule(query="bad query")])


@pytest.mark.parametrize(
    ("existing", "skip", "expected", "checked"),
    [
        # An album to add fails a check: nothing changes, the old link stays.
        ({"Old Artist/Gone (1970)": "/lib/Old Artist/Gone (1970)"}, (), None, 2),
        # A skip glob that matches each failing file lets the album through.
        ({}, ("*/Video (2001)/*.mp4",), {"Flagged/Video (2001)": 4}, 1),
        # An album already shared is not checked again.
        ({"Flagged/Video (2001)": 4}, (), {"Flagged/Video (2001)": 4}, 0),
    ],
)
def test_sync_checks(
    tmp_path: Path,
    existing: dict[str, str | int],
    skip: tuple[str, ...],
    expected: dict[str, int] | None,
    checked: int,
) -> None:
    scenario = Scenario(tmp_path)
    for name, target in existing.items():
        link = scenario.share / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(scenario.album(target) if isinstance(target, int) else target)
    before = scenario.links()
    rules: list[ShareRule] = [FLAGGED] if expected else [GODZ, FLAGGED]
    service = scenario.service()
    report = service.apply(service.plan(rules), PathPatterns(skip))
    links = (
        before
        if expected is None
        else {name: str(scenario.album(i)) for name, i in expected.items()}
    )
    assert (scenario.links(), report.checked, report.blocked) == (
        links,
        checked,
        expected is None,
    )


def test_tool_error_changes_nothing(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    service = scenario.service(FakeChecker([], error=MissingToolError("flac")))
    with pytest.raises(MissingToolError):
        _ = service.apply(service.plan([GODZ]), NO_SKIP)
    assert scenario.links() == {}


def test_archive_albums_share_without_the_archive_folder(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    service = scenario.service()
    plan = service.plan([QueryRule(query='albumartist:"Steve Reich"')])
    _ = service.apply(plan, NO_SKIP)
    assert scenario.links() == {"Steve Reich/Drumming (1974)": str(scenario.album(5))}


def test_link_name_collision_changes_nothing(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    with pytest.raises(LinkCollisionError):
        _ = scenario.service().plan([QueryRule(query="album:Contact")])
    assert scenario.links() == {}


def test_add_refuses_unmatched(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    with pytest.raises(RuleError):
        _ = scenario.service().add(QueryRule(query="albumartist:Nobody"))
    assert (tmp_path / "share.toml").exists() is False


def test_sync_reports_stopped_rules(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    nobody = QueryRule(query="albumartist:Nobody", exclude=True)
    service = scenario.service()
    plan = service.plan([ArtistRule(artist="Nurse With Wound"), nobody])
    _ = service.apply(plan, NO_SKIP)
    assert (plan.stopped, sorted(scenario.links())) == (
        (nobody,),
        ["Nurse With Wound/Chance (1979)", "Nurse With Wound/Live (1984)"],
    )


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        (ArtistRule(artist="Nurse With Wound"), [1, 2]),
        (AlbumRule(album="Contact High"), [3, 6]),
        (AlbumRule(album="Contact High", artist="The Godz"), [3, 6]),
        (AlbumRule(album="Contact High", artist="Godz"), []),
        (PathRule(path=Path("/elsewhere")), []),
    ],
)
def test_rule_selection(tmp_path: Path, rule: ShareRule, expected: list[int]) -> None:
    (selection,) = Scenario(tmp_path).service().select([rule])
    assert [album.id for album in selection.albums] == expected


def test_path_rule_selects_the_albums_under_it(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    rule = PathRule(path=scenario.library_dir / "Nurse With Wound")
    (selection,) = scenario.service().select([rule])
    assert [album.id for album in selection.albums] == [1, 2]


def test_add_then_remove(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    service = scenario.service()
    selection, added = service.add(GODZ)
    _, both = service.add(FLAGGED)
    remaining = service.remove(GODZ)
    assert (
        [album.id for album in selection.albums],
        added,
        both,
        remaining,
        service.rules(),
    ) == ([3], (GODZ,), (GODZ, FLAGGED), (FLAGGED,), (FLAGGED,))


def test_remove_refuses_an_absent_rule(tmp_path: Path) -> None:
    service = Scenario(tmp_path).service()
    _ = service.add(GODZ)
    with pytest.raises(RuleError):
        _ = service.remove(FLAGGED)


def test_dry_run_add_and_remove_keep_the_rules_file(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    _ = scenario.service().add(GODZ)
    dry = scenario.service(dry_run=True)
    _, added = dry.add(FLAGGED)
    remaining = dry.remove(GODZ)
    assert (added, remaining, dry.rules()) == ((GODZ, FLAGGED), (), (GODZ,))
