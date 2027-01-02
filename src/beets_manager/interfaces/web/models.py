from enum import StrEnum
from typing import Annotated, ClassVar, Literal

from music_manager_runtime.config import TomlTable
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from beets_manager.core.albums.proposals import Relation
from beets_manager.core.checks.checks import Severity
from beets_manager.core.config.store import EditValue
from beets_manager.interfaces.web.appearance.selection import AppearanceMode

type FolderState = Literal[
    "accepted", "failed", "stale", "pending", "skipped", "rejected"
]
type Section = Literal["planning", "ready", "unidentified", "failed"]
type Control = Literal["justify", "incomplete", "none"]
type Outcome = Literal["pass", "fail", "blocked", "not_run"]
# How a release's best candidate stands: it passed the similarity threshold, a
# release ID chose it at any similarity, or it fell short of the threshold.
type MatchState = Literal["matched", "chosen", "below_threshold"]


class JobState(StrEnum):
    """Where a job of the import queue is: planned, reviewed, imported, or ended."""

    QUEUED = "queued"
    HASHING = "hashing"
    CHECKING = "checking"
    SCANNING = "scanning"
    LOOKING_UP = "looking_up"
    PREPARING = "preparing"
    READY = "ready"
    UNIDENTIFIED = "unidentified"
    FAILED = "failed"
    IMPORT_QUEUED = "import_queued"
    IMPORTING = "importing"
    IMPORTED = "imported"
    SKIPPED = "skipped"
    ERROR = "error"
    CANCELLED = "cancelled"


PLANNING_STATES = frozenset(
    {
        JobState.QUEUED,
        JobState.HASHING,
        JobState.CHECKING,
        JobState.SCANNING,
        JobState.LOOKING_UP,
        JobState.PREPARING,
    }
)
REVIEW_STATES = frozenset({JobState.READY, JobState.UNIDENTIFIED, JobState.FAILED})
ENDED_STATES = frozenset(
    {JobState.IMPORTED, JobState.SKIPPED, JobState.ERROR, JobState.CANCELLED}
)


class Request(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class NotMediaView(BaseModel):
    kind: Literal["not_media"]


class ContentMismatchView(BaseModel):
    """The file's content is not of its kind; ``description`` is what file names."""

    kind: Literal["content_mismatch"]
    description: str


class UndecodableView(BaseModel):
    kind: Literal["undecodable"]


class DamagedFramesView(BaseModel):
    kind: Literal["damaged_frames"]
    count: int


class TagsAfterStreamView(BaseModel):
    """The tags after the FLAC stream, which flac -t skips."""

    kind: Literal["tags_after_stream"]
    trailers: list[str]


class FlacTestFailedView(BaseModel):
    kind: Literal["flac_test_failed"]


class LowpassCutoffView(BaseModel):
    """A lossy source's lowpass: the drop in dB at the band edge ``edge_hz``."""

    kind: Literal["lowpass_cutoff"]
    drop_db: float
    edge_hz: int


class MalwareFoundView(BaseModel):
    """ClamAV found malware; ``signature`` is the name it reports."""

    kind: Literal["malware_found"]
    signature: str


type DetailView = Annotated[
    NotMediaView
    | ContentMismatchView
    | UndecodableView
    | DamagedFramesView
    | TagsAfterStreamView
    | FlacTestFailedView
    | LowpassCutoffView
    | MalwareFoundView,
    Field(discriminator="kind"),
]


class FindingView(BaseModel):
    """A check's finding on one file, by the file's path in its release."""

    severity: Severity
    path: str
    detail: DetailView


class SourceErrorView(BaseModel):
    """``source`` failed; ``message`` is the error that beets logged for it."""

    kind: Literal["source_error"]
    source: str
    message: str


class ReleaseNotFoundView(BaseModel):
    kind: Literal["release_not_found"]
    source: str
    release_id: str


class GroupUnlistedView(BaseModel):
    """``source`` lists no releases of a group; ``error`` is the request's, if any."""

    kind: Literal["group_unlisted"]
    source: str
    group_id: str
    error: str | None


class NoReleaseGroupsView(BaseModel):
    kind: Literal["no_release_groups"]
    source: str


class ReleaseUnreadView(BaseModel):
    """``source`` did not return a release; ``message`` is the error beets logged."""

    kind: Literal["release_unread"]
    source: str
    release_id: str
    message: str | None


type SourceFailureView = Annotated[
    SourceErrorView
    | ReleaseNotFoundView
    | GroupUnlistedView
    | NoReleaseGroupsView
    | ReleaseUnreadView,
    Field(discriminator="kind"),
]


class CheckFailureView(BaseModel):
    """A check's first failing file, and how many other files fail it."""

    kind: Literal["check"]
    path: str
    detail: DetailView
    others: int


class NoCandidatesView(BaseModel):
    kind: Literal["no_candidates"]


class UnreadableFilesView(BaseModel):
    """beets cannot read a file's tags; ``error`` is the error it raised."""

    kind: Literal["unreadable_files"]
    error: str


class SourceFailedView(BaseModel):
    kind: Literal["source_failed"]
    failure: SourceFailureView


class EmptyGroupView(BaseModel):
    """The release group that the release ID names has no releases."""

    kind: Literal["empty_group"]
    source: str
    group_id: str


class BelowThresholdView(BaseModel):
    """The best match's similarity is below the threshold; both run from 0 to 1."""

    kind: Literal["below_threshold"]
    similarity: float
    threshold: float


class TrackView(BaseModel):
    disc: int
    number: int
    title: str


class IncompleteView(BaseModel):
    """The tracks of the release without a file, of ``tracks``, and stray files.

    ``unassigned`` counts the files that match no track of the release.
    """

    kind: Literal["incomplete"]
    missing: list[TrackView]
    tracks: int
    unassigned: int


class TracksUnavailableView(BaseModel):
    """The source of the match did not return the release's tracks."""

    kind: Literal["tracks_unavailable"]
    source: str
    failure: SourceFailureView


class InLibraryView(BaseModel):
    """The release's folder is in the library folder."""

    kind: Literal["in_library"]


class ManyBlockingView(BaseModel):
    """Several library albums block the import, of which only one can be replaced."""

    kind: Literal["many_blocking"]
    albums: list[str | None]


class SplitAlbumView(BaseModel):
    """The blocking album has its files in ``folders`` folders."""

    kind: Literal["split_album"]
    album: str | None
    relation: Relation
    folders: int


class OutsideLibraryView(BaseModel):
    """The blocking album's folder is no folder inside ``library``."""

    kind: Literal["outside_library"]
    album: str | None
    relation: Relation
    library: str


# Why a component failed, by its facts.
type FailureView = Annotated[
    CheckFailureView
    | NoCandidatesView
    | UnreadableFilesView
    | SourceFailedView
    | EmptyGroupView
    | BelowThresholdView
    | IncompleteView
    | TracksUnavailableView
    | InLibraryView
    | ManyBlockingView
    | SplitAlbumView
    | OutsideLibraryView,
    Field(discriminator="kind"),
]


class ComponentView(BaseModel):
    """A component's outcome for one release, and the override that it takes.

    ``failure`` is why a failed component failed; ``blocked_by`` names the
    component that blocks this one.
    """

    name: str
    label: str
    outcome: Outcome
    failure: FailureView | None
    blocked_by: str | None
    findings: list[FindingView]
    control: Control
    suggestion: str | None
    overridden: bool
    justification: str


class StopperView(BaseModel):
    """A component that stops an import, by its label and its outcome."""

    name: str
    label: str
    outcome: Literal["fail", "not_run", "blocked"]
    failure: FailureView | None
    blocked_by: str | None


class NotAcceptedView(BaseModel):
    """The plan is not accepted; ``stoppers`` are the components that stop it."""

    kind: Literal["not_accepted"]
    stoppers: list[StopperView]


class TooDeepView(BaseModel):
    """The folder has audio files more than one folder below it."""

    kind: Literal["too_deep"]


class NoAudioView(BaseModel):
    kind: Literal["no_audio"]


class HoldsReleasesView(BaseModel):
    """The folder's audio files are in folders that are not named as discs."""

    kind: Literal["holds_releases"]


class InsideReleaseView(BaseModel):
    kind: Literal["inside_release"]
    outer: str


class GoneView(BaseModel):
    kind: Literal["gone"]


class ChangedWhileCheckedView(BaseModel):
    kind: Literal["changed_while_checked"]


class DamagedCacheView(BaseModel):
    """The release's cache file, ``file``, cannot be read."""

    kind: Literal["damaged_cache"]
    file: str


class ChangedSincePlanView(BaseModel):
    kind: Literal["changed_since_plan"]


class UnreadableView(BaseModel):
    kind: Literal["unreadable"]


class SourceNotSearchedView(BaseModel):
    """The release is from ``source``, which the queue does not look up."""

    kind: Literal["source_not_searched"]
    source: str


class DuplicateInRunView(BaseModel):
    """beets would skip the release as a duplicate of the release ``earlier``."""

    kind: Literal["duplicate_in_run"]
    earlier: str


class DeclinedIncompleteView(BaseModel):
    kind: Literal["declined_incomplete"]


class NotReplacingView(BaseModel):
    """The choice declined to replace the library album in ``folder``."""

    kind: Literal["not_replacing"]
    folder: str


class LibraryAlbumView(BaseModel):
    """An album of the library; ``year`` is None when unset."""

    album_id: int
    artist: str
    album: str
    year: int | None


class NoPlannedCandidateView(BaseModel):
    """beets offered no candidate of the planned release; ``offered`` are theirs."""

    kind: Literal["no_planned_candidate"]
    release_id: str
    offered: list[str]


class DuplicateInLibraryView(BaseModel):
    """beets skipped the import as a duplicate of the library's ``albums``."""

    kind: Literal["duplicate_in_library"]
    albums: list[LibraryAlbumView]


class LockedView(BaseModel):
    """Another beets-manager import has the library's lock."""

    kind: Literal["locked"]


class ClosingView(BaseModel):
    """The server is stopping."""

    kind: Literal["closing"]


class InterruptedView(BaseModel):
    """The server stopped before the import began."""

    kind: Literal["interrupted"]


class JobErrorView(BaseModel):
    """Planning or importing raised ``message``."""

    kind: Literal["error"]
    message: str


# Why a release is not ready, or why a job waits or ended as it did.
type ReasonView = Annotated[
    NotAcceptedView
    | TooDeepView
    | NoAudioView
    | HoldsReleasesView
    | InsideReleaseView
    | GoneView
    | ChangedWhileCheckedView
    | DamagedCacheView
    | ChangedSincePlanView
    | UnreadableView
    | SourceNotSearchedView
    | DuplicateInRunView
    | DeclinedIncompleteView
    | NotReplacingView
    | NoPlannedCandidateView
    | DuplicateInLibraryView
    | LockedView
    | ClosingView
    | InterruptedView
    | JobErrorView,
    Field(discriminator="kind"),
]


class FolderRow(BaseModel):
    """A release folder, or a folder that is not one, and its plan's state."""

    id: str
    name: str
    not_utf8: bool
    raw_name: str | None
    state: FolderState
    reason: ReasonView | None


class FolderList(BaseModel):
    folder: str
    rows: list[FolderRow]


type FileKind = Literal["audio", "image", "note", "other"]


class FolderFileView(BaseModel):
    """A file of a folder: its path in the folder, its size in bytes, and its kind."""

    path: str
    size: int
    kind: FileKind


class CandidateView(BaseModel):
    """A release of a metadata source that a release matches, and how closely.

    ``summary`` names its artist, album, year, and track count; ``similarity`` runs
    from 0 to 1.
    """

    summary: str
    similarity: float
    source: str
    release_id: str


class CachedMatchView(BaseModel):
    """The best candidate of a cached match, and the library folder it would get."""

    candidate: CandidateView
    destination: str | None


class FolderDetail(BaseModel):
    """A folder of web.folder, its files, and its cached plan; nothing runs.

    ``cached`` is false when no component has a cached result; ``discs`` are the
    folders in it that are named as discs or sides.
    """

    id: str
    name: str
    not_utf8: bool
    raw_name: str | None
    path: str
    state: FolderState
    reason: ReasonView | None
    files: list[FolderFileView]
    discs: list[str]
    total_bytes: int
    cached: bool
    components: list[ComponentView]
    match: CachedMatchView | None


class PathSegmentView(BaseModel):
    """A segment of a library path: the text beets renders, or its template.

    ``waiting_on`` names the fields and functions that a pending segment needs.
    """

    text: str
    pending: bool
    waiting_on: list[str]


class TagRowView(BaseModel):
    tag: str
    before: list[str]
    after: list[str]
    change: Literal["added", "removed", "changed"]


class FilePreviewView(BaseModel):
    """How importing one file changes it: its path, its tags, and what is stripped.

    ``tags`` names each tag by its beets field, and ``raw_tags`` by its format's
    key; ``stripped`` lists the tags outside the FLAC stream that the import
    removes.
    """

    source: str
    destination: list[PathSegmentView]
    tags: list[TagRowView]
    raw_tags: list[TagRowView]
    stripped: list[str]
    error: str


class LibraryFieldView(BaseModel):
    """A field that beets stores in its library and does not write to the files."""

    field: str
    values: list[str]


class RenameView(BaseModel):
    source: str
    destination: str


class ImagesView(BaseModel):
    """What importing the album does to its folder's other files.

    The folder stays whole when ``kept_for``, an audio file, remains in it.
    """

    renamed: list[RenameView]
    moved: list[RenameView]
    deleted: list[str]
    kept_for: str | None


class ReplacedAlbumView(BaseModel):
    """The library album that an import replaces; ``year`` is None when unset."""

    artist: str
    album: str
    year: int | None
    formats: list[str]


class ReplacementView(BaseModel):
    """The album that the import replaces, and where its folder goes.

    ``album`` is None when the library no longer has the album.
    """

    album: ReplacedAlbumView | None
    folder: str
    moved_to: str | None
    kept_in_place: bool


class PreviewView(BaseModel):
    """Every change that importing a ready release makes."""

    files: list[FilePreviewView]
    fields: list[LibraryFieldView]
    images: ImagesView
    replacement: ReplacementView | None


class ProposalView(BaseModel):
    value: str
    source: str


class ChoiceView(BaseModel):
    category: str
    genres: list[str]
    replace: bool


class ReleaseView(BaseModel):
    id: str
    name: str
    not_utf8: bool
    raw_name: str | None
    path: str
    section: Section
    reason: ReasonView | None
    components: list[ComponentView]
    match: CandidateView | None
    # None while the release has no best candidate.
    match_state: MatchState | None
    others: list[CandidateView]
    # The album folder's segments; empty for a release that is not ready.
    destination: list[PathSegmentView]
    preview: PreviewView | None
    category: ProposalView | None
    genres: list[ProposalView]
    choice: ChoiceView | None


class GenreOption(BaseModel):
    """A genre that the picker offers, and the category it names, if any."""

    name: str
    category: str | None


class JobSummary(BaseModel):
    """A job of the import queue, as the home table lists it.

    ``folder`` is the ID of the job's release folder. ``place`` is the job's place
    among the queued jobs, or in the import lane, from 1; ``done`` and ``total``
    count the files of its stage. ``reason`` says why the job ended as it did, or
    why it waits; ``release_reason`` says why its release is not ready.
    ``revision`` grows with each change of the release that ``GET /api/jobs/{job}``
    returns. ``replacement`` is the album that the import replaces, while the
    job's choice replaces it; ``shared_with`` names the other ready releases of the
    queue that share its album folder, whose names the import settles.
    """

    id: str
    folder: str
    name: str
    not_utf8: bool
    raw_name: str | None
    state: JobState
    place: int | None
    done: int
    total: int
    reason: ReasonView | None
    revision: int
    section: Section
    release_reason: ReasonView | None
    match: CandidateView | None
    destination: list[PathSegmentView]
    replacement: ReplacementView | None
    shared_with: list[str]


class JobDetail(BaseModel):
    """A job's release, with its checks, its match, its changes, and its choice."""

    id: str
    revision: int
    release: ReleaseView


class QueueView(BaseModel):
    # Every field is in each response, so the generated client types none optional.
    model_config: ClassVar[ConfigDict] = ConfigDict(
        json_schema_serialization_defaults_required=True
    )

    # Grows with each change of a job, which the events announce.
    version: int
    jobs: list[JobSummary] = Field(default_factory=list[JobSummary])
    # The searched sources, as "A or B".
    sources: str = ""
    manual: bool = False
    genre_options: list[GenreOption] = Field(default_factory=list[GenreOption])
    category_options: list[str] = Field(default_factory=list[str])
    added_genres: list[str] = Field(default_factory=list[str])
    # The description of the last bulk change, while Undo can restore it.
    undo: str | None = None


class FolderName(BaseModel):
    """A folder of web.folder, by its ID and the name that the pages show."""

    id: str
    name: str


class EnqueueResult(BaseModel):
    """The jobs that a request queued, and the folders that it skipped.

    A folder is skipped while its job has not ended.
    """

    jobs: list[str]
    skipped: list[FolderName]


# Why the queue refuses a command for some jobs: they are not ready to import, have
# begun importing or ended, are not in review, or have no choice to change.
type Refusal = Literal["not_ready", "not_cancellable", "not_in_review", "no_choice"]


class RefusedJobsView(BaseModel):
    """The jobs whose state refuses a command, by the names of their releases."""

    kind: Refusal
    names: list[str]


class JobsRefused(BaseModel):
    """The body of a refusal: why, and the jobs, or the text of another refusal."""

    detail: RefusedJobsView | str


class JobProgressView(BaseModel):
    """A job's state, its place, and its files done of its files in that state."""

    id: str
    state: JobState
    place: int | None
    done: int
    total: int


class QueueProgress(BaseModel):
    jobs: list[JobProgressView]


class LogLines(BaseModel):
    start: int
    lines: list[str]


class EnqueueRequest(Request):
    """The folders to queue; ``release_id`` matches the one folder to that release."""

    folders: Annotated[list[str], Field(min_length=1)]
    release_id: Annotated[
        str | None,
        Field(
            description="A release ID or URL of the metadata sources, for one folder"
        ),
    ] = None
    rerun: Annotated[
        bool, Field(description="Run every check again, whatever is cached")
    ] = False


class RerunRequest(Request):
    """The checks to run again, each with the checks that depend on it."""

    checks: Annotated[
        list[str], Field(description="The checks by name; none runs every check")
    ]


class JobsRequest(Request):
    jobs: Annotated[list[str], Field(min_length=1)]


class CancelRequest(Request):
    """The jobs to cancel, or, with ``all``, every job that has not begun importing."""

    jobs: list[str] = Field(default_factory=list[str])
    all: bool = False


class OverrideRequest(Request):
    check: str
    enabled: bool
    justification: str = ""


class IdentifyRequest(Request):
    answer: str


class ManualSheet(Request):
    text: str


class ChoiceRequest(Request):
    category: str
    # In the order in which the import applies them.
    genres: list[str]
    replace: bool


class BatchOverride(Request):
    """An override of ``check`` on each of ``jobs``, with one justification."""

    check: str
    enabled: bool
    justification: str = ""
    jobs: Annotated[list[str], Field(min_length=1)]


class BatchRequest(Request):
    """The overrides, then one change to the choice of each of ``jobs``.

    A field that is unset changes nothing. Removed genres go first; added genres
    follow the genres that remain, in order.
    """

    jobs: list[str] = Field(default_factory=list[str])
    overrides: list[BatchOverride] = Field(default_factory=list[BatchOverride])
    category: str | None = None
    add_genres: list[str] = Field(default_factory=list[str])
    remove_genres: list[str] = Field(default_factory=list[str])
    replace: bool | None = None


class GenreRequest(Request):
    genre: str


class Empty(Request):
    pass


class SettingsView(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(validate_by_name=True)

    # The JSON schema of config.toml.
    settings_schema: Annotated[dict[str, JsonValue], Field(alias="schema")]
    effective: TomlTable
    user: TomlTable


class SettingsEdit(Request):
    path: Annotated[list[str], Field(min_length=2)]
    value: EditValue | None


class SettingsUpdate(Request):
    edits: list[SettingsEdit]


class SettingsSaved(BaseModel):
    restart: bool


class SettingProblemView(BaseModel):
    """A validation error of config.toml at ``path``: table names, keys, indexes."""

    path: list[str | int]
    message: str


class SettingsRefused(BaseModel):
    """Why a save wrote nothing: the error text, and each error at its key."""

    detail: str
    problems: list[SettingProblemView]


class PrimedGenres(BaseModel):
    added: list[str]


class ThemeView(BaseModel):
    """A theme: its ID, name, and appearances, and its reasons and warnings.

    ``error`` says why an invalid theme is invalid; ``warnings`` names each key of
    an appearance table that a valid theme ignores.
    """

    id: str
    name: str
    appearances: list[Literal["light", "dark"]]
    valid: bool
    error: str | None
    warnings: list[str]


class AppearanceView(BaseModel):
    """The theme that applies, the mode, and every theme, the default first."""

    theme: str
    mode: AppearanceMode
    themes: list[ThemeView]


class AppearanceUpdate(Request):
    theme: str | None = None
    mode: AppearanceMode | None = None
