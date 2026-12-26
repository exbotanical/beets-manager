import shutil
import threading
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.lock import Flock

from beets_manager.actions.import_.admission import ChangedSincePlan
from beets_manager.actions.import_.questions import NotReplacing
from beets_manager.core.checks.checks import Severity
from beets_manager.core.library.backend import DuplicateInLibrary, LibraryAlbum
from beets_manager.core.plan.component import Gone
from beets_manager.core.plan.store import ResultStore
from beets_manager.interfaces.web.models import (
    PLANNING_STATES,
    REVIEW_STATES,
    ChoiceView,
    DamagedFramesView,
    DetailView,
    DuplicateInLibraryView,
    ImagesView,
    IncompleteView,
    JobState,
    LibraryAlbumView,
    ProposalView,
    RenameView,
    ReplacedAlbumView,
    ReplacementView,
)
from beets_manager.interfaces.web.outcomes import COMPONENT_LABELS
from beets_manager.interfaces.web.queue.commands import (
    Batch,
    CheckOverride,
    ChoiceChange,
)
from beets_manager.interfaces.web.queue.entries import Choice
from beets_manager.interfaces.web.queue.manager import JobConflictError
from beets_manager.interfaces.web.queue.reasons import Locked
from tests.beets_env import AlbumSpec
from tests.interfaces.cli.albums import release
from tests.interfaces.web.gates import Gates, gated_contexts
from tests.interfaces.web.harness import WebHarness, states, wait_for
from tests.plugins.fakesource import FakeCatalog

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.interfaces.web.models import (
        PathSegmentView,
        PreviewView,
        ReleaseView,
        TagRowView,
    )
    from beets_manager.interfaces.web.queue.manager import Job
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
HASHING = "hashing"
LOOKING_UP = "looking up releases"
CATEGORY_FORMAT = "$category/$albumartist/$album%aunique{}/$track $title"


@pytest.fixture
def web(beets_env: BeetsEnv, tmp_path: Path) -> WebHarness:
    return WebHarness(beets_env, tmp_path)


def _albums(web: WebHarness) -> list[str]:
    return sorted(album.album for album in web.env.open().albums())


def _choice(job: Job) -> Choice:
    choice = job.view.choice
    if choice is None:
        raise AssertionError(job.view)
    return Choice(choice.category, tuple(choice.genres), replace=choice.replace)


def _imported(services: Services, *jobs: Job) -> None:
    """Submit ``jobs`` for import, and wait until each has ended."""
    services.queue.submit([job.id for job in jobs])
    wait_for(lambda: all(job.state not in _WAITING for job in jobs))


_WAITING = frozenset({JobState.IMPORT_QUEUED, JobState.IMPORTING})


def _gated(web: WebHarness) -> tuple[Services, Gates]:
    gates = Gates(lambda: False)
    return web.services(gated_contexts(web.context, gates)), gates


def _planning(jobs: Sequence[Job]) -> bool:
    return any(job.state in PLANNING_STATES for job in jobs)


def test_the_review_groups_releases_as_ready_unidentified_and_failed(
    web: WebHarness,
) -> None:
    ready = web.folder("one", DRUMMING)
    unmatched = web.folder("two", EIGHTEEN)
    failed = web.folder("three", TRAINS)
    web.damage(failed / "01.flac", FAILED_FRAMES)
    web.env.write_releases(FakeCatalog(releases=[DRUMMING, TRAINS]))
    services = web.services()
    jobs = web.start(services, [ready, unmatched, failed])
    reviewed = states(jobs)
    controls = {c.name: c.control for c in jobs[2].view.components}
    services.queue.close()
    assert (reviewed, controls["decode"], controls["malware"]) == (
        [JobState.READY, JobState.UNIDENTIFIED, JobState.FAILED],
        "justify",
        "none",
    )


def test_an_override_justified_in_the_review_is_recorded_on_import(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    web.damage(folder / "01.flac", FAILED_FRAMES)
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.override(job.id, "decode", enabled=True, justification=JUSTIFICATION)
    reviewed = job.state
    _imported(services, job)
    (album,) = web.env.open().albums()
    assert (reviewed, job.state, JUSTIFICATION in album.check_overrides) == (
        JobState.READY,
        JobState.IMPORTED,
        True,
    )


def test_an_incomplete_album_imports_with_consent_and_no_override_record(
    web: WebHarness,
) -> None:
    folder = web.folder("partial", DRUMMING)
    web.env.write_releases(FakeCatalog(releases=[PARTIAL]))
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.identify(job.id, "rel-drumming")
    controls = {c.name: c.control for c in job.view.components}
    services.queue.override(job.id, "completeness", enabled=True, justification="")
    reviewed = job.state
    _imported(services, job)
    (album,) = web.env.open().albums()
    assert (
        controls["completeness"],
        reviewed,
        album.missing,
        album.check_overrides,
    ) == ("incomplete", JobState.READY, 1, "")


def test_an_identified_release_is_ready(web: WebHarness) -> None:
    folder = web.folder("two", EIGHTEEN)
    web.env.write_releases(FakeCatalog())
    services = web.services()
    (job,) = web.start(services, [folder])
    before = job.state
    web.env.write_releases(FakeCatalog(releases=[EIGHTEEN]))
    services.queue.identify(job.id, "rel-18")
    services.queue.close()
    assert (before, job.view.section) == (JobState.UNIDENTIFIED, "ready")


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
    _ = web.folder("one", DRUMMING)
    _ = web.folder("two", EIGHTEEN)
    services = web.services()
    replacing, imported = web.start(services, [web.downloads])
    queue = services.queue
    queue.add_genre("Kosmische")
    queue.add_genre("Zeuhl")
    queue.choose(imported.id, Choice("noise", ("Kosmische",), replace=False))
    queue.choose(replacing.id, Choice("noise", ("Zeuhl",), replace=False))
    _imported(services, replacing, imported)
    known = web.services().settings.load().vocabulary.known_genres
    assert (
        _albums(web),
        earlier.exists(),
        known,
        (replacing.state, replacing.reason),
    ) == (
        ["Drumming", "Music for 18 Musicians"],
        True,
        ("Kosmische",),
        (JobState.SKIPPED, NotReplacing(earlier)),
    )


def test_the_import_lane_waits_while_another_process_holds_the_lock(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    with Flock(web.harness.dirs.lock_file, shared=False):
        services.queue.submit([job.id])
        wait_for(lambda: job.reason == Locked())
        waiting = (job.state, services.queue.snapshot().jobs[0].place)
    wait_for(lambda: job.state is JobState.IMPORTED)
    assert (waiting, job.reason, _albums(web)) == (
        (JobState.IMPORT_QUEUED, 1),
        None,
        ["Drumming"],
    )


def test_a_folder_imported_elsewhere_while_the_lock_is_held_is_skipped(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    with Flock(web.harness.dirs.lock_file, shared=False):
        services.queue.submit([job.id])
        wait_for(lambda: job.reason == Locked())
        shutil.rmtree(folder)
    wait_for(lambda: job.state is JobState.SKIPPED)
    assert (job.reason, _albums(web)) == (Gone(), [])


def test_an_album_that_enters_the_library_after_the_plan_skips_the_import(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    album = web.env.music / "Steve Reich/Drumming"
    album_id = web.env.add_album(AlbumSpec("Steve Reich", "Drumming", album, year=1974))
    _imported(services, job)
    view = services.queue.snapshot().jobs[0]
    assert (job.state, job.reason, view.reason) == (
        JobState.SKIPPED,
        DuplicateInLibrary((LibraryAlbum(album_id, "Steve Reich", "Drumming", 1974),)),
        DuplicateInLibraryView(
            kind="duplicate_in_library",
            albums=[
                LibraryAlbumView(
                    album_id=album_id, artist="Steve Reich", album="Drumming", year=1974
                )
            ],
        ),
    )


def test_a_release_changed_after_its_review_is_skipped(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    with (folder / "01.flac").open("ab") as handle:
        _ = handle.write(b"\0")
    _imported(services, job)
    assert (_albums(web), job.state, job.reason) == (
        [],
        JobState.SKIPPED,
        ChangedSincePlan(),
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
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.add_genre("Kosmische")
    services.queue.choose(job.id, Choice("noise", ("Kosmische",), replace=False))
    services.queue.cancel([job.id])
    services.queue.close()
    assert (
        job.state,
        _albums(web),
        web.config_file.read_bytes(),
        known.read_bytes(),
    ) == (JobState.CANCELLED, [], config, b"Zeuhl\n")


def test_cancelling_a_planning_job_leaves_the_others_planning(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = WebHarness(beets_env, tmp_path, "resources.workers = 2")
    folders = [web.folder(name, DRUMMING) for name in ("one", "two", "three")]
    services, gates = _gated(web)
    gates.set(HASHING, closed=True)
    jobs = web.enqueue(services, folders)
    wait_for(lambda: states(jobs).count(JobState.HASHING) == 2)
    services.queue.cancel([jobs[0].id])
    started = states(jobs)
    gates.set(HASHING, closed=False)
    wait_for(lambda: not _planning(jobs))
    planned = states(jobs)
    services.queue.close()
    assert (started, planned, jobs[0].entry) == (
        [JobState.CANCELLED, JobState.HASHING, JobState.QUEUED],
        [JobState.CANCELLED, JobState.READY, JobState.READY],
        None,
    )


def test_each_queued_job_has_its_place_and_a_later_enqueue_follows(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = WebHarness(beets_env, tmp_path, "resources.workers = 1")
    folders = [web.folder(name, DRUMMING) for name in ("one", "two", "three")]
    services, gates = _gated(web)
    gates.set(HASHING, closed=True)
    first = web.enqueue(services, folders[:2])
    wait_for(lambda: first[0].state is JobState.HASHING)
    _ = web.enqueue(services, folders[2:])
    places = [job.place for job in services.queue.snapshot().jobs]
    gates.set(HASHING, closed=False)
    services.queue.close()
    assert places == [None, 1, 2]


def test_a_job_whose_folder_is_gone_ends_before_its_import(web: WebHarness) -> None:
    reviewed = web.folder("one", DRUMMING)
    planning = web.folder("two", EIGHTEEN)
    kept = web.folder("three", TRAINS)
    services, gates = _gated(web)
    ready, still = web.start(services, [reviewed, kept])
    gates.set(HASHING, closed=True)
    (held,) = web.enqueue(services, [planning])
    wait_for(lambda: held.state is JobState.HASHING)
    shutil.rmtree(reviewed)
    shutil.rmtree(planning)
    _ = services.queue.progress()
    ended = [(job.state, job.reason) for job in (ready, held, still)]
    gates.set(HASHING, closed=False)
    services.queue.close()
    assert ended == [
        (JobState.CANCELLED, Gone()),
        (JobState.CANCELLED, Gone()),
        (JobState.READY, None),
    ]


def test_a_ready_job_imports_while_another_still_plans(web: WebHarness) -> None:
    first = web.folder("one", DRUMMING)
    second = web.folder("two", EIGHTEEN)
    services, gates = _gated(web)
    (ready,) = web.start(services, [first])
    gates.set(LOOKING_UP, closed=True)
    (planning,) = web.enqueue(services, [second])
    wait_for(lambda: planning.state is JobState.LOOKING_UP)
    _imported(services, ready)
    during = (ready.state, planning.state)
    gates.set(LOOKING_UP, closed=False)
    wait_for(lambda: planning.state is JobState.READY)
    services.queue.close()
    assert (during, _albums(web)) == (
        (JobState.IMPORTED, JobState.LOOKING_UP),
        ["Drumming"],
    )


def test_a_job_waiting_for_the_lookup_lane_looks_up_and_shows_no_checks(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = WebHarness(beets_env, tmp_path, "resources.workers = 2")
    folders = [web.folder("one", DRUMMING), web.folder("two", EIGHTEEN)]
    services, gates = _gated(web)
    gates.set(LOOKING_UP, closed=True)
    jobs = web.enqueue(services, folders)
    wait_for(lambda: states(jobs) == [JobState.LOOKING_UP] * 2)
    progress = [(view.done, view.total) for view in services.queue.progress()[1]]
    gates.set(LOOKING_UP, closed=False)
    wait_for(lambda: not _planning(jobs))
    planned = states(jobs)
    services.queue.close()
    assert (progress, planned) == ([(0, 0), (0, 0)], [JobState.READY] * 2)


def test_the_import_lane_imports_in_the_order_of_submission(web: WebHarness) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services = web.services()
    first, second = web.start(services, [one, two])
    with Flock(web.harness.dirs.lock_file, shared=False):
        services.queue.submit([second.id])
        services.queue.submit([first.id])
        wait_for(lambda: second.reason == Locked())
        places = [job.place for job in services.queue.snapshot().jobs]
    wait_for(lambda: first.state is JobState.IMPORTED)
    library = web.env.open().albums()
    assert (places, [album.album for album in sorted(library, key=lambda a: a.id)]) == (
        [2, 1],
        ["Music for 18 Musicians", "Drumming"],
    )


def test_a_cancelled_job_waiting_for_import_leaves_the_lane(web: WebHarness) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services = web.services()
    first, second = web.start(services, [one, two])
    with Flock(web.harness.dirs.lock_file, shared=False):
        services.queue.submit([first.id, second.id])
        wait_for(lambda: first.reason == Locked())
        services.queue.cancel([first.id])
    wait_for(lambda: second.state is JobState.IMPORTED)
    assert (first.state, _albums(web)) == (
        JobState.CANCELLED,
        ["Music for 18 Musicians"],
    )


def test_cancel_all_cancels_every_job_that_has_not_begun_importing(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services, gates = _gated(web)
    (reviewed,) = web.start(services, [one])
    gates.set(HASHING, closed=True)
    (planning,) = web.enqueue(services, [two])
    wait_for(lambda: planning.state is JobState.HASHING)
    services.queue.cancel_all()
    wait_for(lambda: not services.queue.busy())
    services.queue.close()
    assert (states([reviewed, planning]), _albums(web)) == (
        [JobState.CANCELLED, JobState.CANCELLED],
        [],
    )


@pytest.mark.parametrize("state", [JobState.IMPORTED, JobState.CANCELLED])
def test_an_ended_job_cannot_be_cancelled_and_its_folder_can_be_queued_again(
    web: WebHarness, state: JobState
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    if state is JobState.IMPORTED:
        _imported(services, job)
        folder = web.folder("one", DRUMMING)
    else:
        services.queue.cancel([job.id])
    with pytest.raises(JobConflictError):
        services.queue.cancel([job.id])
    (again,) = web.enqueue(services, [folder])
    services.queue.close()
    assert (job.state, again.id != job.id) == (state, True)


def test_a_folder_with_a_live_job_is_skipped(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    _ = web.start(services, [folder])
    again = web.enqueue(services, [folder])
    services.queue.close()
    assert again == []


def test_clear_removes_the_ended_jobs_alone(web: WebHarness) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services = web.services()
    cancelled, kept = web.start(services, [one, two])
    services.queue.cancel([cancelled.id])
    services.queue.clear()
    remaining = [job.id for job in services.queue.snapshot().jobs]
    services.queue.close()
    assert remaining == [kept.id]


def test_a_command_for_a_job_outside_its_review_is_a_conflict(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.cancel([job.id])
    refused: list[str] = []
    for command in (
        lambda: services.queue.choose(job.id, Choice("", (), replace=False)),
        lambda: services.queue.submit([job.id]),
    ):
        with pytest.raises(JobConflictError):
            command()
        refused.append(job.state)
    services.queue.close()
    assert refused == [JobState.CANCELLED, JobState.CANCELLED]


def _segments(segments: list[PathSegmentView]) -> list[tuple[str, bool]]:
    return [(segment.text, segment.pending) for segment in segments]


def _warnings(view: ReleaseView) -> list[tuple[str, str, DetailView]]:
    return [
        (component.name, finding.path, finding.detail)
        for component in view.components
        for finding in component.findings
        if finding.severity is Severity.WARNING
    ]


def _rows(rows: list[TagRowView], tag: str) -> list[tuple[list[str], list[str], str]]:
    return [(row.before, row.after, row.change) for row in rows if row.tag == tag]


def _preview(services: Services, job: Job) -> PreviewView:
    preview = services.queue.detail(job.id).release.preview
    if preview is None:
        raise AssertionError(job)
    return preview


def test_a_ready_release_shows_its_match_destination_changes_and_replacement(
    seeded: Environment,
) -> None:
    folders = seeded.folders
    web = seeded.web
    services = web.services()
    replacing, warned = web.start(services, [folders.replacing, folders.warned])
    preview = _preview(services, replacing)
    reviewed = states([replacing, warned])
    services.queue.close()
    view = replacing.view
    album_dir = "Steve Reich/Different Trains"
    fields = {field.field: field.values for field in preview.fields}
    first = preview.files[0]
    assert (
        reviewed,
        None if view.match is None else (view.match.source, view.match.release_id),
        [other.release_id for other in view.others],
        _segments(view.destination),
        preview.images,
        preview.replacement,
        (fields["category"], fields["genres"]),
        (_rows(first.tags, "genres"), _rows(first.raw_tags, "GENRE")),
        view.category,
        view.genres,
        (_warnings(view), _warnings(warned.view)),
    ) == (
        [JobState.READY, JobState.READY],
        ("FakeSource", "rel-trains"),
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
            album=ReplacedAlbumView(
                artist="Steve Reich",
                album="Different Trains",
                year=2000,
                formats=["FLAC"],
            ),
            folder=str(seeded.replaced),
            moved_to=preview.replacement.moved_to if preview.replacement else None,
            kept_in_place=False,
        ),
        (["Western Art Music"], ["Minimalism"]),
        ([([], ["Minimalism"], "added")], [([], ["Minimalism"], "added")]),
        ProposalView(value="Western Art Music", source="the album it replaces"),
        [ProposalView(value="Minimalism", source="the album it replaces")],
        (
            [],
            [("decode", "01.flac", DamagedFramesView(kind="damaged_frames", count=3))],
        ),
    )


def test_both_genre_rows_follow_the_choice_in_its_order(seeded: Environment) -> None:
    web = seeded.web
    services = web.services()
    (job,) = web.start(services, [seeded.folders.ready])
    services.queue.choose(job.id, Choice("Jazz", ("Zeuhl", "Krautrock"), replace=False))
    first = _preview(services, job).files[0]
    services.queue.close()
    added: list[tuple[list[str], list[str], str]] = [
        ([], ["Zeuhl", "Krautrock"], "added")
    ]
    assert (_rows(first.tags, "genres"), _rows(first.raw_tags, "GENRE")) == (
        added,
        added,
    )


def test_the_imported_album_keeps_the_genres_in_the_chosen_order(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    order = ("Zeuhl", "Krautrock", "Ambient")
    services.queue.choose(job.id, Choice("Jazz", order, replace=False))
    services.queue.choose(
        job.id, Choice("Jazz", ("Ambient", "Zeuhl", "Krautrock"), replace=False)
    )
    _imported(services, job)
    (album,) = web.env.open().albums()
    assert album.genres == ("Ambient", "Zeuhl", "Krautrock")


def test_the_import_strips_the_id3v1_tag_of_the_first_file(seeded: Environment) -> None:
    web = seeded.web
    services = web.services()
    (job,) = web.start(services, [seeded.folders.ready])
    stripped = [file.stripped for file in _preview(services, job).files]
    services.queue.close()
    assert stripped == [["ID3v1"], []]


def test_a_category_segment_follows_the_choice(web: WebHarness) -> None:
    web.env.write_path_format(CATEGORY_FORMAT)
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.choose(job.id, Choice("Jazz", (), replace=False))
    jazz = _segments(job.view.destination)
    services.queue.choose(job.id, Choice("Electronic", (), replace=False))
    electronic = _segments(job.view.destination)
    services.queue.close()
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
    services = web.services()
    imported = [folders.ready, folders.warned, folders.replacing, folders.undecodable]
    jobs = web.start(services, imported)
    replacing = jobs[2]
    choice = _choice(replacing)
    services.queue.choose(
        replacing.id, Choice(choice.category, choice.genres, replace=True)
    )
    previewed = sorted(
        path for job in jobs for path in _joined(_preview(services, job))
    )
    _imported(services, *jobs)
    library = web.env.open()
    albums = {"Drumming", "Music for 18 Musicians", "Different Trains", "Re"}
    paths = sorted(
        str(item.path.relative_to(web.env.music))
        for album in library.albums()
        if album.album in albums
        for item in library.album_items(album.id)
    )
    assert previewed == paths


def test_ready_jobs_that_preview_one_folder_name_each_other(web: WebHarness) -> None:
    web.env.write_path_format("$category/$track $title")
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services = web.services()
    first, second = web.start(services, [one, two])
    services.queue.choose(first.id, Choice("Jazz", (), replace=False))
    services.queue.choose(second.id, Choice("Jazz", (), replace=False))
    jobs = {job.id: job for job in services.queue.snapshot().jobs}
    shared = (jobs[first.id].shared_with, jobs[second.id].shared_with)
    services.queue.close()
    assert shared == (["two"], ["one"])


def test_a_job_is_ready_while_a_later_one_still_looks_up(web: WebHarness) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services, gates = _gated(web)
    (ready,) = web.start(services, [one])
    gates.set(LOOKING_UP, closed=True)
    (looking,) = web.enqueue(services, [two])
    wait_for(lambda: looking.state is JobState.LOOKING_UP)
    jobs = services.queue.snapshot().jobs
    rows = sorted((job.section, _segments(job.destination)[0]) for job in jobs)
    gates.set(LOOKING_UP, closed=False)
    wait_for(lambda: not _planning([ready, looking]))
    services.queue.close()
    assert rows == [
        ("planning", ("$albumartist", True)),
        ("ready", ("Steve Reich", False)),
    ]


def test_a_fixture_release_s_segments_before_and_after_its_lookup(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    (job,) = web.enqueue(services, [seeded.folders.ready])
    before = _segments(job.view.destination)
    wait_for(lambda: job.state in REVIEW_STATES)
    after = _segments(job.view.destination)
    services.queue.close()
    assert (before, after) == (
        [("$albumartist", True), ("$album%aunique{}", True)],
        [("Steve Reich", False), ("Drumming", False)],
    )


def test_the_states_follow_the_review_and_the_import(seeded: Environment) -> None:
    folders = seeded.folders
    web = seeded.web
    services = web.services()
    jobs = web.start(services, [folders.ready, folders.replacing])
    reviewed = states(jobs)
    _imported(services, *jobs)
    assert (reviewed, states(jobs)) == (
        [JobState.READY, JobState.READY],
        [JobState.IMPORTED, JobState.SKIPPED],
    )


def test_closing_the_queue_finishes_the_album_in_progress_and_cancels_the_rest(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    _ = web.folder("two", EIGHTEEN)
    services = web.services()
    closing = threading.Thread(target=services.queue.close)

    def close_at_first(phase: str) -> None:
        if phase.startswith("album 1/1"):
            web.on_begin = None
            closing.start()

    first, second = web.start(services, [web.downloads])
    web.on_begin = close_at_first
    services.queue.submit([first.id, second.id])
    wait_for(lambda: second.state is JobState.CANCELLED)
    closing.join()
    assert (_albums(web), states([first, second]), one.exists()) == (
        ["Drumming"],
        [JobState.IMPORTED, JobState.CANCELLED],
        False,
    )


def test_every_component_of_a_plan_has_a_label(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    names = [component.name for component in job.view.components]
    services.queue.close()
    assert (len(names), [name for name in names if name not in COMPONENT_LABELS]) == (
        len(COMPONENT_LABELS),
        [],
    )


def test_closing_the_queue_cancels_the_jobs_in_review(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.close()
    assert (job.state, services.queue.busy()) == (JobState.CANCELLED, False)


def _categories(*jobs: Job) -> list[str | None]:
    return [None if (c := job.view.choice) is None else c.category for job in jobs]


def test_a_batch_changes_every_job_in_one_version_and_undo_restores_them(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services = web.services()
    jobs = web.start(services, [one, two])
    queue = services.queue
    before = _categories(*jobs)
    ids = tuple(job.id for job in jobs)
    queue.batch(Batch(ids, (), ChoiceChange(category="Jazz")))
    batched = _categories(*jobs)
    undo = queue.snapshot().undo
    queue.undo()
    restored = (_categories(*jobs), queue.snapshot().undo)
    queue.close()
    assert (batched, undo, restored) == (
        ["Jazz", "Jazz"],
        "set category Jazz on 2 releases",
        (before, None),
    )


def test_a_batch_category_re_renders_each_category_segment(web: WebHarness) -> None:
    web.env.write_path_format(CATEGORY_FORMAT)
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services = web.services()
    jobs = web.start(services, [one, two])

    def first_segments() -> list[tuple[str, bool]]:
        return [_segments(job.view.destination)[0] for job in jobs]

    before = first_segments()
    services.queue.batch(
        Batch(tuple(job.id for job in jobs), (), ChoiceChange(category="Jazz"))
    )
    batched = first_segments()
    services.queue.undo()
    restored = first_segments()
    services.queue.close()
    assert (batched, restored) == ([("Jazz", False), ("Jazz", False)], before)


def test_a_batch_appends_its_genres_in_their_order(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.choose(job.id, Choice("Jazz", ("Zeuhl",), replace=False))
    change = ChoiceChange(add_genres=("Krautrock", "Ambient"))
    services.queue.batch(Batch((job.id,), (), change))
    services.queue.close()
    assert _choice(job).genres == ("Zeuhl", "Krautrock", "Ambient")


def test_a_batch_override_readies_two_failing_jobs_and_undo_fails_them_again(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    web.damage(one / "01.flac", FAILED_FRAMES)
    web.damage(two / "01.flac", FAILED_FRAMES)
    services = web.services()
    jobs = web.start(services, [one, two])
    override = CheckOverride(
        "decode",
        enabled=True,
        justification=JUSTIFICATION,
        jobs=tuple(job.id for job in jobs),
    )
    services.queue.batch(Batch((), (override,), ChoiceChange()))
    batched = states(jobs)
    services.queue.undo()
    restored = states(jobs)
    services.queue.close()
    assert (batched, restored) == (
        [JobState.READY, JobState.READY],
        [JobState.FAILED, JobState.FAILED],
    )


def _overridden(web: WebHarness, *folders: Path) -> tuple[Services, list[Job]]:
    """Queue ``folders``, each failing decode, and override each one."""
    for folder in folders:
        web.damage(folder / "01.flac", FAILED_FRAMES)
    services = web.services()
    jobs = web.start(services, list(folders))
    for job in jobs:
        services.queue.override(
            job.id, "decode", enabled=True, justification=JUSTIFICATION
        )
    return services, jobs


EDITED = ChoiceView(category="Jazz", genres=["Zeuhl"], replace=False)


def test_an_override_of_a_ready_job_keeps_its_choice(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services, (job,) = _overridden(web, folder)
    services.queue.choose(job.id, Choice("Jazz", ("Zeuhl",), replace=False))
    services.queue.override(job.id, "decode", enabled=True, justification="again")
    services.queue.close()
    assert job.view.choice == EDITED


def test_a_batch_override_of_ready_jobs_keeps_their_choices(web: WebHarness) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", EIGHTEEN)
    services, jobs = _overridden(web, one, two)
    for job in jobs:
        services.queue.choose(job.id, Choice("Jazz", ("Zeuhl",), replace=False))
    override = CheckOverride(
        "decode",
        enabled=True,
        justification="again",
        jobs=tuple(job.id for job in jobs),
    )
    services.queue.batch(Batch((), (override,), ChoiceChange()))
    services.queue.close()
    assert [job.view.choice for job in jobs] == [EDITED, EDITED]


def test_the_first_override_of_a_failed_job_proposes_its_choice(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services, (job,) = _overridden(web, folder)
    view = job.view
    services.queue.close()
    proposed = None if view.category is None else view.category.value
    assert view.choice == ChoiceView(
        category=proposed or "",
        genres=[genre.value for genre in view.genres],
        replace=False,
    )


def test_closing_the_queue_while_jobs_plan_stops_each_thread_it_started(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = WebHarness(beets_env, tmp_path, "resources.workers = 2")
    folders = [web.folder(name, DRUMMING) for name in ("one", "two", "three")]
    before = set(threading.enumerate())
    services, gates = _gated(web)
    gates.set(HASHING, closed=True)
    jobs = web.enqueue(services, folders)
    wait_for(lambda: states(jobs).count(JobState.HASHING) == 2)
    services.queue.close()
    alive = [thread.name for thread in set(threading.enumerate()) - before]
    assert (states(jobs), alive) == ([JobState.CANCELLED] * 3, [])


def _missing(job: Job) -> list[str]:
    """Return the titles of the tracks that the job's completeness check misses."""
    failure = next(c for c in job.view.components if c.name == "completeness").failure
    if not isinstance(failure, IncompleteView):
        return []
    return [track.title for track in failure.missing]


def test_a_rerun_reads_the_folder_again_and_matches_the_files_left(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    ready = (job.state, _missing(job))
    (folder / "02.flac").unlink()
    services.queue.rerun(job.id, frozenset({"match"}))
    wait_for(lambda: job.state not in PLANNING_STATES)
    assert (ready, job.state, _missing(job)) == (
        (JobState.READY, []),
        JobState.FAILED,
        ["Part II"],
    )


def test_a_rerun_of_a_job_whose_folder_is_gone_ends_it(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    shutil.rmtree(folder)
    services.queue.rerun(job.id, frozenset())
    wait_for(lambda: job.state not in PLANNING_STATES)
    assert (job.state, job.reason) == (JobState.CANCELLED, Gone())


def test_a_rerun_of_a_job_outside_its_review_is_a_conflict(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.cancel([job.id])
    with pytest.raises(JobConflictError):
        services.queue.rerun(job.id, frozenset())


def _candidates(view: ReleaseView) -> list[str]:
    return [candidate.release_id for candidate in view.others]


def _damaged_drumming(web: WebHarness) -> Path:
    """Write a Drumming download that matches, and fails its decode check."""
    folder = web.folder("one", DRUMMING)
    web.damage(folder / "01.flac", FAILED_FRAMES)
    web.env.write_releases(FakeCatalog(releases=[DRUMMING, TRAINS, EIGHTEEN]))
    return folder


def test_each_match_states_whether_it_passed_was_chosen_or_fell_short(
    web: WebHarness,
) -> None:
    ready = web.folder("one", DRUMMING)
    short = web.folder("two", EIGHTEEN)
    web.env.write_releases(FakeCatalog(releases=[DRUMMING, TRAINS]))
    services = web.services()
    jobs = web.start(services, [ready, short])
    before = [job.view.match_state for job in jobs]
    services.queue.identify(jobs[1].id, "rel-trains")
    services.queue.close()
    assert (before, jobs[1].view.match_state) == (
        ["matched", "below_threshold"],
        "chosen",
    )


def test_an_identified_release_still_lists_the_candidates_of_its_search(
    web: WebHarness,
) -> None:
    folder = _damaged_drumming(web)
    services = web.services()
    (job,) = web.start(services, [folder])
    searched = _candidates(job.view)
    services.queue.identify(job.id, "rel-trains")
    state, match = job.state, job.view.match
    services.queue.close()
    assert (
        state,
        searched,
        None if match is None else match.release_id,
        _candidates(job.view),
    ) == (
        JobState.FAILED,
        ["rel-trains", "rel-18"],
        "rel-trains",
        ["rel-drumming", "rel-18"],
    )


def test_a_rerun_of_an_identified_release_keeps_the_release_it_was_matched_to(
    web: WebHarness,
) -> None:
    folder = _damaged_drumming(web)
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.identify(job.id, "rel-trains")
    services.queue.rerun(job.id, frozenset({"decode"}))
    wait_for(lambda: job.state not in PLANNING_STATES)
    match = job.view.match
    services.queue.close()
    assert (None if match is None else match.release_id, job.view.match_state) == (
        "rel-trains",
        "chosen",
    )


def test_an_identify_whose_plan_cannot_run_is_a_conflict_that_changes_nothing(
    web: WebHarness,
) -> None:
    folder = _damaged_drumming(web)
    services = web.services()
    (job,) = web.start(services, [folder])
    revision = job.revision
    cache_file = ResultStore(web.harness.dirs.lookup_results).path(folder)
    _ = cache_file.write_text("{", encoding="utf-8")
    with pytest.raises(JobConflictError):
        services.queue.identify(job.id, "rel-trains")
    after = (job.state, job.revision)
    services.queue.close()
    assert after == (JobState.FAILED, revision)


def test_an_id_that_matches_no_release_keeps_the_candidates_of_the_search(
    web: WebHarness,
) -> None:
    folder = _damaged_drumming(web)
    services = web.services()
    (job,) = web.start(services, [folder])
    services.queue.identify(job.id, "rel-none")
    view = job.view
    services.queue.close()
    assert (view.match, view.match_state, _candidates(view)) == (
        None,
        None,
        ["rel-drumming", "rel-trains", "rel-18"],
    )
