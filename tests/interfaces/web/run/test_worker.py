from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.lock import Flock
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController

from beets_manager.actions.import_.admission import CHANGED
from beets_manager.core.checks.checks import Severity
from beets_manager.interfaces.web.models import (
    ChoiceView,
    ImagesView,
    Phase,
    PreviewView,
    ProposalView,
    ReleaseStage,
    ReleaseView,
    RenameView,
    ReplacementView,
)
from beets_manager.interfaces.web.run.io import RunIO
from beets_manager.interfaces.web.run.log import RunLog
from beets_manager.interfaces.web.run.manager import RunActiveError
from beets_manager.interfaces.web.run.state import (
    AddGenre,
    Batch,
    Cancel,
    CheckOverride,
    ChoiceChange,
    Choose,
    Identify,
    Override,
    Submit,
    Undo,
)
from beets_manager.interfaces.web.run.views import COMPONENT_LABELS
from beets_manager.interfaces.web.run.worker import NOT_INCLUDED
from beets_manager.workflows.plan import select_releases
from tests.beets_env import AlbumSpec
from tests.interfaces.cli.albums import release
from tests.interfaces.web.harness import WebHarness, key, view_of, wait_for
from tests.plugins.fakesource import FakeCatalog

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.core.config.model import Settings
    from beets_manager.interfaces.web.models import PathSegmentView, TagRowView
    from beets_manager.interfaces.web.run.manager import Run
    from beets_manager.interfaces.web.run.state import Command
    from beets_manager.interfaces.web.services import Services
    from tests.beets_env import BeetsEnv
    from tests.interfaces.web.fixtures import Environment

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
EIGHTEEN = release("rel-18", "Steve Reich", "Music for 18 Musicians", ["Pulses"])
TRAINS = release("rel-trains", "Steve Reich", "Different Trains", ["America"])
PARTIAL = release(
    "rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II", "Part III"]
)
# More than check.max_damaged_frames
FAILED_FRAMES = 51
JUSTIFICATION = "a scratched pressing; the damage is on the record"


@pytest.fixture
def web(beets_env: BeetsEnv, tmp_path: Path) -> WebHarness:
    return WebHarness(beets_env, tmp_path)


def _finished(run: Run) -> bool:
    return run.phase in {Phase.FINISHED, Phase.CANCELLED}


def _send(run: Run, *commands: Command) -> None:
    """Send each command and wait until the worker has published its result."""
    for command in commands:
        version = run.state.snapshot()[0]
        run.send(command)
        wait_for(run, lambda r, v=version: r.state.snapshot()[0] > v)


def _albums(web: WebHarness) -> list[str]:
    return sorted(album.album for album in web.env.open().albums())


def test_the_review_groups_releases_as_ready_unidentified_and_failed(
    web: WebHarness,
) -> None:
    ready = web.folder("one", DRUMMING)
    unmatched = web.folder("two", EIGHTEEN)
    failed = web.folder("three", TRAINS)
    web.damage(failed / "01.flac", FAILED_FRAMES)
    web.env.write_releases(FakeCatalog(releases=[DRUMMING, TRAINS]))
    services = web.services()
    run = web.start(services, [web.downloads])
    sections = {view.id: view.section for view in run.state.snapshot()[1].releases}
    controls = {c.name: c.control for c in view_of(run, failed).components}
    assert (run.phase, sections, controls["decode"], controls["malware"]) == (
        Phase.REVIEWING,
        {key(ready): "ready", key(unmatched): "unidentified", key(failed): "failed"},
        "justify",
        "none",
    )
    run.send(Cancel())
    wait_for(run, _finished)


def _submitted(run: Run) -> None:
    run.send(Submit())
    wait_for(run, _finished)


def test_an_override_justified_in_the_review_is_recorded_on_import(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    web.damage(folder / "01.flac", FAILED_FRAMES)
    run = web.start(web.services(), [folder])
    _send(
        run, Override(key(folder), "decode", enabled=True, justification=JUSTIFICATION)
    )
    section = view_of(run, folder).section
    _submitted(run)
    (album,) = web.env.open().albums()
    assert (section, run.phase, JUSTIFICATION in album.check_overrides) == (
        "ready",
        Phase.FINISHED,
        True,
    )


def test_an_incomplete_album_imports_with_consent_and_no_override_record(
    web: WebHarness,
) -> None:
    folder = web.folder("partial", DRUMMING)
    web.env.write_releases(FakeCatalog(releases=[PARTIAL]))
    run = web.start(web.services(), [folder])
    _send(run, Identify(key(folder), "rel-drumming"))
    controls = {c.name: c.control for c in view_of(run, folder).components}
    _send(run, Override(key(folder), "completeness", enabled=True, justification=""))
    section = view_of(run, folder).section
    _submitted(run)
    (album,) = web.env.open().albums()
    assert (
        controls["completeness"],
        section,
        album.missing,
        album.check_overrides,
    ) == (
        "incomplete",
        "ready",
        1,
        "",
    )


def test_an_identified_release_is_ready(web: WebHarness) -> None:
    folder = web.folder("two", EIGHTEEN)
    web.env.write_releases(FakeCatalog())
    run = web.start(web.services(), [folder])
    before = view_of(run, folder).section
    web.env.write_releases(FakeCatalog(releases=[EIGHTEEN]))
    _send(run, Identify(key(folder), "rel-18"))
    assert (before, view_of(run, folder).section) == ("unidentified", "ready")
    run.send(Cancel())
    wait_for(run, _finished)


def _earlier_drumming(web: WebHarness) -> Path:
    album = web.env.music / "Steve Reich/Drumming"
    _ = web.env.add_album(AlbumSpec("Steve Reich", "Drumming", album))
    album.mkdir(parents=True)
    _ = (album / "01 One.flac").write_bytes(b"16-bit")
    return album


def test_only_the_genres_added_for_an_imported_album_become_known(
    web: WebHarness,
) -> None:
    earlier = _earlier_drumming(web)
    replacing = web.folder("one", DRUMMING)
    imported = web.folder("two", EIGHTEEN)
    run = web.start(web.services(), [web.downloads])
    _send(
        run,
        AddGenre("Kosmische"),
        AddGenre("Zeuhl"),
        Choose(key(imported), "noise", ("Kosmische",), replace=False),
        Choose(key(replacing), "noise", ("Zeuhl",), replace=False),
    )
    _submitted(run)
    summary = run.state.snapshot()[1].summary
    known = web.services().settings.load().vocabulary.known_genres
    assert (
        _albums(web),
        earlier.exists(),
        known,
        None if summary is None else summary.refused,
    ) == (
        ["Drumming", "Music for 18 Musicians"],
        True,
        ("Kosmische",),
        [f"{replacing}: not replacing {earlier}"],
    )


def test_a_submit_while_another_process_holds_the_lock_imports_later(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    run = web.start(web.services(), [folder])
    with Flock(web.harness.dirs.lock_file, shared=False):
        _send(run, Submit())
        refused = (run.phase, run.state.snapshot()[1].error is not None)
    _submitted(run)
    assert (refused, run.phase, _albums(web)) == (
        (Phase.REVIEWING, True),
        Phase.FINISHED,
        ["Drumming"],
    )


def test_a_release_changed_after_its_review_is_refused(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    run = web.start(web.services(), [folder])
    with (folder / "01.flac").open("ab") as handle:
        _ = handle.write(b"\0")
    _submitted(run)
    summary = run.state.snapshot()[1].summary
    assert (_albums(web), None if summary is None else summary.refused) == (
        [],
        [f"{folder}: {CHANGED}"],
    )


@pytest.mark.parametrize("listed", [False, True], ids=["unset", "file"])
def test_cancel_writes_nothing(
    beets_env: BeetsEnv, tmp_path: Path, *, listed: bool
) -> None:
    known = tmp_path / "known-genres.txt"
    _ = known.write_text("Zeuhl\n", encoding="utf-8")
    setting = [f'vocabulary.known_genres = "{known}"'] if listed else []
    web = WebHarness(beets_env, tmp_path, *setting)
    folder = web.folder("one", DRUMMING)
    config = web.config_file.read_bytes()
    run = web.start(web.services(), [folder])
    _send(
        run,
        AddGenre("Kosmische"),
        Choose(key(folder), "noise", ("Kosmische",), replace=False),
    )
    run.send(Cancel())
    wait_for(run, _finished)
    assert (
        run.phase,
        _albums(web),
        web.config_file.read_bytes(),
        known.read_bytes(),
    ) == (Phase.CANCELLED, [], config, b"Zeuhl\n")


def _candidate_id(candidate: str | None) -> str | None:
    """Return the release ID that ends a candidate's description."""
    return None if candidate is None else candidate.rsplit(maxsplit=1)[-1]


def _segments(segments: list[PathSegmentView]) -> list[tuple[str, bool]]:
    return [(segment.text, segment.pending) for segment in segments]


def _warnings(view: ReleaseView) -> list[tuple[str, str, str]]:
    return [
        (component.name, finding.path, finding.detail)
        for component in view.components
        for finding in component.findings
        if finding.severity is Severity.WARNING
    ]


def _rows(rows: list[TagRowView], tag: str) -> list[tuple[list[str], list[str], str]]:
    return [(row.before, row.after, row.change) for row in rows if row.tag == tag]


def _preview(run: Run, folder: Path) -> PreviewView:
    preview = view_of(run, folder).preview
    if preview is None:
        raise AssertionError(view_of(run, folder))
    return preview


def test_a_ready_release_shows_its_match_destination_changes_and_replacement(
    seeded: Environment,
) -> None:
    folders = seeded.folders
    web = seeded.web
    run = web.start(web.services(), [folders.replacing, folders.warned])
    replacing = view_of(run, folders.replacing)
    warned = view_of(run, folders.warned)
    preview = _preview(run, folders.replacing)
    run.send(Cancel())
    wait_for(run, _finished)
    album_dir = "Steve Reich/Different Trains"
    fields = {field.field: field.values for field in preview.fields}
    first = preview.files[0]
    assert (
        (replacing.section, warned.section),
        _candidate_id(replacing.match),
        [_candidate_id(other) for other in replacing.others],
        _segments(replacing.destination),
        preview.images,
        preview.replacement,
        (fields["category"], fields["genres"]),
        (_rows(first.tags, "genres"), _rows(first.raw_tags, "GENRE")),
        replacing.category,
        replacing.genres,
        (_warnings(replacing), _warnings(warned)),
    ) == (
        ("ready", "ready"),
        "rel-trains",
        ["rel-18", "rel-drumming"],
        [("Steve Reich", False), ("Different Trains", False)],
        ImagesView(
            renamed=[],
            moved=[
                RenameView(source="back.png", destination=f"{album_dir}/back.png"),
                RenameView(source="cover.jpg", destination=f"{album_dir}/cover.jpg"),
            ],
            deleted=["notes.txt"],
            kept_for=None,
        ),
        ReplacementView(
            album=f"Steve Reich - Different Trains (2000, FLAC) in {seeded.replaced}",
            folder=str(seeded.replaced),
            moved_to=preview.replacement.moved_to if preview.replacement else None,
            kept_in_place=False,
        ),
        (["Western Art Music"], ["Minimalism"]),
        ([([], ["Minimalism"], "added")], [([], ["Minimalism"], "added")]),
        ProposalView(value="Western Art Music", source="the album it replaces"),
        [ProposalView(value="Minimalism", source="the album it replaces")],
        ([], [("decode", "01.flac", "3 damaged frames")]),
    )


def test_both_genre_rows_follow_the_choice(seeded: Environment) -> None:
    folder = seeded.folders.ready
    web = seeded.web
    run = web.start(web.services(), [folder])
    _send(run, Choose(key(folder), "Jazz", ("Zeuhl",), replace=False))
    first = _preview(run, folder).files[0]
    run.send(Cancel())
    wait_for(run, _finished)
    assert (_rows(first.tags, "genres"), _rows(first.raw_tags, "GENRE")) == (
        [([], ["Zeuhl"], "added")],
        [([], ["Zeuhl"], "added")],
    )


def test_the_import_strips_the_id3v1_tag_of_the_first_file(seeded: Environment) -> None:
    folder = seeded.folders.ready
    web = seeded.web
    run = web.start(web.services(), [folder])
    stripped = [file.stripped for file in _preview(run, folder).files]
    run.send(Cancel())
    wait_for(run, _finished)
    assert stripped == [["ID3v1"], []]


CATEGORY_FORMAT = "$category/$albumartist/$album%aunique{}/$track $title"


def test_a_category_segment_follows_the_choice(web: WebHarness) -> None:
    web.env.write_path_format(CATEGORY_FORMAT)
    folder = web.folder("one", DRUMMING)
    run = web.start(web.services(), [folder])
    _send(run, Choose(key(folder), "Jazz", (), replace=False))
    jazz = _segments(view_of(run, folder).destination)
    _send(run, Choose(key(folder), "Electronic", (), replace=False))
    electronic = _segments(view_of(run, folder).destination)
    run.send(Cancel())
    wait_for(run, _finished)
    assert (jazz, electronic) == (
        [("Jazz", False), ("Steve Reich", False), ("Drumming", False)],
        [("Electronic", False), ("Steve Reich", False), ("Drumming", False)],
    )


def _joined(preview: PreviewView) -> list[str]:
    return [
        "/".join(segment.text for segment in file.destination)
        for file in preview.files
        if not any(segment.pending for segment in file.destination)
    ]


def test_the_joined_segments_are_the_imported_path(seeded: Environment) -> None:
    folders = seeded.folders
    web = seeded.web
    imported = [folders.ready, folders.warned, folders.replacing, folders.undecodable]
    run = web.start(web.services(), imported)
    choice = view_of(run, folders.replacing).choice
    if choice is None:
        raise AssertionError(view_of(run, folders.replacing))
    _send(
        run,
        Choose(
            key(folders.replacing), choice.category, tuple(choice.genres), replace=True
        ),
    )
    previewed = sorted(
        path for folder in imported for path in _joined(_preview(run, folder))
    )
    _submitted(run)
    library = web.env.open()
    albums = {"Drumming", "Music for 18 Musicians", "Different Trains", "Re"}
    paths = sorted(
        str(item.path.relative_to(web.env.music))
        for album in library.albums()
        if album.album in albums
        for item in library.album_items(album.id)
    )
    assert previewed == paths


def test_releases_that_preview_one_folder_name_each_other(web: WebHarness) -> None:
    web.env.write_path_format("$category/$track $title")
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    run = web.start(web.services(), [one, two])
    _send(
        run,
        Choose(key(one), "Jazz", (), replace=False),
        Choose(key(two), "Jazz", (), replace=False),
    )
    shared = (_preview(run, one).shared_with, _preview(run, two).shared_with)
    run.send(Cancel())
    wait_for(run, _finished)
    assert shared == (["two"], ["one"])


def _starting(web: WebHarness, services: Services, folders: list[Path]) -> Run:
    """Start a run of the releases of ``folders`` without waiting for its review."""
    settings = services.settings.load()
    with web.context(_quiet(settings)) as context:
        releases = select_releases(context, folders, ()).releases
    return services.runs.start(releases, settings, services.run_dependencies)


def _quiet(settings: Settings) -> RunIO:
    return RunIO(
        settings, ShutdownController(lambda _: None), RunLog(), ProgressState()
    )


def test_each_release_fills_in_as_it_is_planned(web: WebHarness) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    web.env.write_releases(FakeCatalog(releases=web.releases, lookup_seconds=0.5))
    services = web.services()
    run = _starting(web, services, [one, two])
    seen: list[list[tuple[str, list[tuple[str, bool]]]]] = []

    def one_planned(started: Run) -> bool:
        view = started.state.snapshot()[1]
        rows = [(r.section, _segments(r.destination)) for r in view.releases]
        if view.phase is Phase.PLANNING and rows and rows[0][0] == "ready":
            seen.append(rows)
            return True
        return False

    wait_for(run, one_planned)
    wait_for(run, lambda r: r.phase is Phase.REVIEWING)
    run.send(Cancel())
    wait_for(run, _finished)
    assert seen[0] == [
        ("ready", [("Steve Reich", False), ("Drumming", False)]),
        ("planning", [("$albumartist", True), ("$album%aunique{}", True)]),
    ]


def test_a_fixture_release_s_segments_before_and_after_its_lookup(
    seeded: Environment,
) -> None:
    folder = seeded.folders.ready
    web = seeded.web
    services = web.services()
    run = _starting(web, services, [folder])
    before = _segments(run.state.snapshot()[1].releases[0].destination)
    wait_for(run, lambda r: r.phase is Phase.REVIEWING)
    after = _segments(view_of(run, folder).destination)
    run.send(Cancel())
    wait_for(run, _finished)
    assert (before, after) == (
        [("$albumartist", True), ("$album%aunique{}", True)],
        [("Steve Reich", False), ("Drumming", False)],
    )


def _stages(run: Run) -> list[ReleaseStage]:
    return [row.stage for row in run.channels.progress.releases()]


def test_the_stages_follow_the_review_and_the_import(seeded: Environment) -> None:
    folders = seeded.folders
    web = seeded.web
    run = web.start(web.services(), [folders.ready, folders.replacing])
    reviewed = _stages(run)
    _submitted(run)
    assert (reviewed, _stages(run)) == (
        [ReleaseStage.PLANNED, ReleaseStage.PLANNED],
        [ReleaseStage.IMPORTED, ReleaseStage.SKIPPED],
    )


def test_a_second_run_cannot_start_during_a_review(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    run = web.start(services, [folder])
    with pytest.raises(RunActiveError):
        _ = web.start(services, [folder])
    run.send(Cancel())
    wait_for(run, _finished)


def test_a_stop_while_applying_finishes_the_album_in_progress(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    _ = web.folder("two", EIGHTEEN)
    services = web.services()

    def stop_at_first(phase: str) -> None:
        if phase.startswith("album 1/2"):
            services.runs.stop()

    web.on_begin = stop_at_first
    run = web.start(services, [web.downloads])
    _submitted(run)
    summary = run.state.snapshot()[1].summary
    assert (
        _albums(web),
        None if summary is None else (summary.imported, summary.interrupted),
        one.exists(),
    ) == (["Drumming"], (1, True), False)


def test_every_component_of_a_plan_has_a_label(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    run = web.start(services, [folder])
    names = [component.name for component in view_of(run, folder).components]
    services.runs.close()
    assert (len(names), [name for name in names if name not in COMPONENT_LABELS]) == (
        len(COMPONENT_LABELS),
        [],
    )


def test_closing_the_manager_during_a_review_cancels_the_run(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    run = web.start(services, [folder])
    services.runs.close()
    assert (run.phase, run.thread.is_alive()) == (Phase.CANCELLED, False)


def _categories(run: Run, *folders: Path) -> list[str | None]:
    return [
        None if (choice := view_of(run, folder).choice) is None else choice.category
        for folder in folders
    ]


def test_a_batch_changes_every_release_in_one_view_and_undo_restores_them(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    run = web.start(web.services(), [one, two])
    before = _categories(run, one, two)
    version = run.state.snapshot()[0]
    _send(run, Batch((key(one), key(two)), (), ChoiceChange(category="Jazz")))
    batched = (run.state.snapshot()[0] - version, _categories(run, one, two))
    undo = run.state.snapshot()[1].undo
    _send(run, Undo())
    restored = (_categories(run, one, two), run.state.snapshot()[1].undo)
    run.send(Cancel())
    wait_for(run, _finished)
    assert (batched, undo, restored) == (
        (1, ["Jazz", "Jazz"]),
        "set category Jazz on 2 releases",
        (before, None),
    )


def test_a_batch_category_re_renders_each_category_segment(web: WebHarness) -> None:
    web.env.write_path_format(CATEGORY_FORMAT)
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    run = web.start(web.services(), [one, two])

    def first_segments() -> list[tuple[str, bool]]:
        return [_segments(view_of(run, f).destination)[0] for f in (one, two)]

    before = first_segments()
    _send(run, Batch((key(one), key(two)), (), ChoiceChange(category="Jazz")))
    batched = first_segments()
    _send(run, Undo())
    restored = first_segments()
    run.send(Cancel())
    wait_for(run, _finished)
    assert (batched, restored) == ([("Jazz", False), ("Jazz", False)], before)


def test_a_batch_override_readies_two_failing_releases_and_undo_fails_them_again(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    web.damage(one / "01.flac", FAILED_FRAMES)
    web.damage(two / "01.flac", FAILED_FRAMES)
    run = web.start(web.services(), [one, two])
    override = CheckOverride(
        "decode",
        enabled=True,
        justification=JUSTIFICATION,
        releases=(key(one), key(two)),
    )
    _send(run, Batch((), (override,), ChoiceChange()))
    batched = [view_of(run, folder).section for folder in (one, two)]
    _send(run, Undo())
    restored = [view_of(run, folder).section for folder in (one, two)]
    run.send(Cancel())
    wait_for(run, _finished)
    assert (batched, restored) == (["ready", "ready"], ["failed", "failed"])


def test_a_skipped_release_is_not_imported(web: WebHarness) -> None:
    kept = web.folder("one", DRUMMING)
    skipped = web.folder("two", EIGHTEEN)
    run = web.start(web.services(), [kept, skipped])
    choice = view_of(run, skipped).choice
    if choice is None:
        raise AssertionError(view_of(run, skipped))
    _send(
        run,
        Choose(
            key(skipped),
            choice.category,
            tuple(choice.genres),
            replace=False,
            include=False,
        ),
    )
    _submitted(run)
    summary = run.state.snapshot()[1].summary
    assert (
        _albums(web),
        None if summary is None else summary.refused,
        _stages(run),
    ) == (
        ["Drumming"],
        [f"{skipped}: {NOT_INCLUDED}"],
        [ReleaseStage.IMPORTED, ReleaseStage.SKIPPED],
    )


def _choices(run: Run, *folders: Path) -> list[ChoiceView | None]:
    return [view_of(run, folder).choice for folder in folders]


def _overridden(web: WebHarness, *folders: Path) -> Run:
    """Start a run of ``folders``, each failing decode, and override each one."""
    for folder in folders:
        web.damage(folder / "01.flac", FAILED_FRAMES)
    run = web.start(web.services(), list(folders))
    for folder in folders:
        _send(
            run,
            Override(key(folder), "decode", enabled=True, justification=JUSTIFICATION),
        )
    return run


EDITED = ChoiceView(category="Jazz", genres=["Zeuhl"], replace=False, include=False)


def _edit(run: Run, folder: Path) -> None:
    _send(run, Choose(key(folder), "Jazz", ("Zeuhl",), replace=False, include=False))


def test_an_override_of_a_ready_release_keeps_its_choice(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    run = _overridden(web, folder)
    _edit(run, folder)
    _send(run, Override(key(folder), "decode", enabled=True, justification="again"))
    kept = _choices(run, folder)
    _submitted(run)
    summary = run.state.snapshot()[1].summary
    assert (kept, _albums(web), None if summary is None else summary.refused) == (
        [EDITED],
        [],
        [f"{folder}: {NOT_INCLUDED}"],
    )


def test_a_batch_override_of_ready_releases_keeps_their_choices(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    run = _overridden(web, one, two)
    _edit(run, one)
    _edit(run, two)
    override = CheckOverride(
        "decode",
        enabled=True,
        justification="again",
        releases=(key(one), key(two)),
    )
    _send(run, Batch((), (override,), ChoiceChange()))
    kept = _choices(run, one, two)
    _submitted(run)
    assert (kept, _albums(web)) == ([EDITED, EDITED], [])


def test_the_first_override_of_a_failed_release_proposes_its_choice(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    run = _overridden(web, folder)
    view = view_of(run, folder)
    run.send(Cancel())
    wait_for(run, _finished)
    proposed = None if view.category is None else view.category.value
    assert view.choice == ChoiceView(
        category=proposed or "",
        genres=[genre.value for genre in view.genres],
        replace=False,
        include=True,
    )
