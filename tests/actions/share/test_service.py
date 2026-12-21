from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import MissingToolError
from music_manager_runtime.fs import sha256_file

from beets_manager.actions.share.rules import AlbumRule, ArtistRule, PathRule, QueryRule
from beets_manager.common.errors import LinkCollisionError, RuleError, RulesMissingError
from beets_manager.core.config.model import LinkKind
from tests.actions.share.scenario import (
    ALBUMS,
    TRACK,
    FakeChecker,
    Justifications,
    Scenario,
    overriding,
)

if TYPE_CHECKING:
    from beets_manager.actions.share.rules import ShareRule
    from tests.fakes import FakeLibrary

NO_SKIP = overriding()
GODZ = QueryRule(query="albumartist:Godz album::^Contact")
FLAGGED = ArtistRule(artist="Flagged")


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (
            LinkKind.SYMLINK,
            ["+ Flagged/Video (2001)", "+ The Godz/Contact High (1966)"],
        ),
        (
            LinkKind.HARDLINK,
            [
                f"+ Flagged/Video (2001)/{TRACK}",
                f"+ The Godz/Contact High (1966)/{TRACK}",
            ],
        ),
    ],
)
def test_dry_run_changes_nothing_and_checks_nothing(
    tmp_path: Path, kind: LinkKind, expected: list[str]
) -> None:
    scenario = Scenario(tmp_path, kind)
    service = scenario.service(dry_run=True)
    report = service.apply(service.plan([FLAGGED, GODZ]), NO_SKIP)
    assert (
        scenario.share.exists(),
        report.checked,
        report.skipped,
        scenario.emitted,
    ) == (False, 0, (), expected)


def test_missing_rules_file(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    with pytest.raises(RulesMissingError):
        _ = scenario.service().rules()
    assert scenario.share.exists() is False


def test_rejected_query(tmp_path: Path) -> None:
    with pytest.raises(RuleError):
        _ = Scenario(tmp_path).service().plan([QueryRule(query="bad query")])


REICH = ArtistRule(artist="Steve Reich")
DRUMMING = "Steve Reich/Drumming (1974)"
VIDEO = "Flagged/Video (2001)"
CONTACT = "The Godz/Contact High (1966)"


@pytest.mark.parametrize("kind", LinkKind)
@pytest.mark.parametrize(
    ("existing", "sync", "expected"),
    [
        # The album that fails is skipped; the other links, and the unwanted goes.
        ((5,), ((GODZ, FLAGGED), ()), ([CONTACT], 2, (4,))),
        # A skip glob that matches each failing file lets the album through.
        ((), ((FLAGGED,), ("*/Video (2001)/*.mp4",)), ([VIDEO], 1, ())),
        # An album already shared is not checked again.
        ((4,), ((FLAGGED,), ()), ([VIDEO], 0, ())),
    ],
    ids=["failing", "skip-glob", "shared"],
)
def test_a_full_sync_skips_only_the_album_that_fails(
    tmp_path: Path,
    kind: LinkKind,
    existing: tuple[int, ...],
    sync: tuple[tuple[ShareRule, ...], tuple[str, ...]],
    expected: tuple[list[str], int, tuple[int, ...]],
) -> None:
    scenario = Scenario(tmp_path, kind)
    scenario.share_albums(*existing)
    service = scenario.service()
    rules, skip = sync
    report = service.apply(service.plan(rules), overriding(*skip))
    shared, checked, skipped = expected
    assert (scenario.shared(), report.checked, report.skipped) == (
        shared,
        checked,
        tuple(scenario.album(i) for i in skipped),
    )


def test_an_album_that_fails_keeps_the_links_it_has(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path, LinkKind.HARDLINK)
    scenario.share_albums(4)
    _ = (scenario.album(4) / "video.mp4").write_bytes(b"video")
    service = scenario.service()
    report = service.apply(service.plan([FLAGGED, GODZ]), NO_SKIP)
    files = sorted(
        str(p.relative_to(scenario.share)) for p in scenario.share.rglob("*.*")
    )
    assert (report.skipped, files) == (
        (scenario.album(4),),
        [f"{VIDEO}/{TRACK}", f"{CONTACT}/{TRACK}"],
    )


@pytest.mark.parametrize("kind", LinkKind)
@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        # Only the album in scope is checked and linked; no link goes.
        ((5,), ([1, 5], [5], 2, ())),
        # The album in scope fails: it is skipped, and nothing changes.
        ((4,), ([1], [4], 2, (4,))),
        # An album outside the rules is in no plan.
        ((2,), ([1], list[int](), 3, ())),
    ],
    ids=["shares", "fails", "unselected"],
)
def test_a_scoped_sync_checks_and_links_only_its_albums(
    tmp_path: Path,
    kind: LinkKind,
    scope: tuple[int, ...],
    expected: tuple[list[int], list[int], int, tuple[int, ...]],
) -> None:
    scenario = Scenario(tmp_path, kind)
    scenario.share_albums(1)
    checker = FakeChecker([scenario.album(4) / "video.mp4"])
    service = scenario.service(checker)
    plan = service.plan_scoped(
        [REICH, FLAGGED, GODZ], [scenario.album(i) for i in scope]
    )
    report = service.apply(plan, NO_SKIP)
    shared, checked, others, skipped = expected
    assert (
        scenario.shared(),
        checker.checked,
        plan.others,
        report.skipped,
    ) == (
        [ALBUMS[i - 1][3] for i in shared],
        [scenario.album(i) for i in checked],
        others,
        tuple(scenario.album(i) for i in skipped),
    )


@pytest.mark.parametrize("kind", LinkKind)
def test_a_scoped_sync_ignores_the_state_of_other_albums(
    tmp_path: Path, kind: LinkKind
) -> None:
    scenario = Scenario(tmp_path, kind)
    blocking = scenario.share / ALBUMS[3][3]
    blocking.parent.mkdir(parents=True)
    _ = blocking.write_text("not a link\n")
    service = scenario.service()
    # The albums 3 and 6 would share as one link, and album 4 fails a check.
    rules = [REICH, FLAGGED, QueryRule(query="album:Contact")]
    plan = service.plan_scoped(rules, [scenario.album(5)])
    report = service.apply(plan, NO_SKIP)
    assert (scenario.shared(), plan.others, report.skipped) == (
        [DRUMMING],
        2,
        (),
    )


@pytest.mark.parametrize("kind", LinkKind)
def test_a_scoped_sync_removes_only_the_links_of_the_removed_albums(
    tmp_path: Path, kind: LinkKind
) -> None:
    scenario = Scenario(tmp_path, kind)
    scenario.share_albums(1, 3, 5)
    library = scenario.library()
    # Album 5 is replaced, and album 6 shares its folder with album 3.
    library.remove_album(5)
    library.remove_album(6)
    service = scenario.service(library=library)
    # Album 1 lost its rule, so its links are a change that only share sync makes.
    rules = [GODZ, QueryRule(query="album::(?i)live")]
    removed = [scenario.album(5), scenario.album(6)]
    plan = service.plan_scoped(rules, [scenario.album(2)], removed)
    _ = service.apply(plan, NO_SKIP)
    assert scenario.shared() == [ALBUMS[i - 1][3] for i in (1, 2, 3)]


@pytest.mark.parametrize("kind", LinkKind)
def test_tool_error_changes_nothing(tmp_path: Path, kind: LinkKind) -> None:
    scenario = Scenario(tmp_path, kind)
    service = scenario.service(FakeChecker([], error=MissingToolError("flac")))
    with pytest.raises(MissingToolError):
        _ = service.apply(service.plan([GODZ]), NO_SKIP)
    assert scenario.shared() == []


def test_link_name_collision_changes_nothing(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    with pytest.raises(LinkCollisionError):
        _ = scenario.service().plan([QueryRule(query="album:Contact")])
    assert scenario.shared() == []


def test_add_refuses_unmatched(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    with pytest.raises(RuleError):
        _ = scenario.service().add(QueryRule(query="albumartist:Nobody"))
    assert (tmp_path / "share.toml").exists() is False


@pytest.mark.parametrize("kind", LinkKind)
def test_sync_reports_stopped_rules(tmp_path: Path, kind: LinkKind) -> None:
    scenario = Scenario(tmp_path, kind)
    nobody = QueryRule(query="albumartist:Nobody", exclude=True)
    service = scenario.service()
    plan = service.plan([ArtistRule(artist="Nurse With Wound"), nobody])
    _ = service.apply(plan, NO_SKIP)
    assert (plan.stopped, scenario.shared()) == (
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


def _video_override(scenario: Scenario) -> tuple[FakeLibrary, Justifications]:
    """Share album 4 with its failing video overridden; return the library."""
    _ = (scenario.album(4) / "video.mp4").write_bytes(b"video")
    library = scenario.library()
    service = scenario.service(library=library)
    justifications = Justifications()
    skip = overriding("*/video.mp4", justifications=justifications)
    _ = service.apply(service.plan([FLAGGED]), skip)
    scenario.share_albums()
    return library, justifications


@pytest.mark.parametrize("kind", LinkKind)
def test_an_override_is_justified_and_recorded(tmp_path: Path, kind: LinkKind) -> None:
    scenario = Scenario(tmp_path, kind)
    library, justifications = _video_override(scenario)
    digest = sha256_file(scenario.album(4) / "video.mp4").hex()
    assert (justifications.asked, library.records[4].check_overrides) == (
        [(scenario.album(4), "content", "content: data on 1 of 2 files")],
        (
            "2026-12-09 content video.mp4: data. Justification: checked by ear"
            f" [sha256 {digest}]"
        ),
    )


@pytest.mark.parametrize(
    ("content", "expected"),
    [(b"video", ([VIDEO], ())), (b"changed", (list[str](), (4,)))],
    ids=["unchanged", "changed"],
)
def test_a_later_sync_honours_an_override_while_the_file_is_unchanged(
    tmp_path: Path, content: bytes, expected: tuple[list[str], tuple[int, ...]]
) -> None:
    scenario = Scenario(tmp_path)
    library, justifications = _video_override(scenario)
    _ = (scenario.album(4) / "video.mp4").write_bytes(content)
    service = scenario.service(library=library)
    report = service.apply(service.plan([FLAGGED]), NO_SKIP)
    shared, skipped = expected
    assert (scenario.shared(), report.skipped, len(justifications.asked)) == (
        shared,
        tuple(scenario.album(i) for i in skipped),
        1,
    )
