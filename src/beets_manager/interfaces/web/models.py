from enum import StrEnum
from typing import Annotated, ClassVar, Literal

from music_manager_runtime.config import TomlTable
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from beets_manager.core.checks.checks import Severity
from beets_manager.core.config.model import Appearance, Theme
from beets_manager.core.config.store import EditValue

type FolderState = Literal[
    "accepted", "failed", "stale", "pending", "skipped", "rejected"
]
type Section = Literal["planning", "ready", "unidentified", "failed"]
type Control = Literal["justify", "incomplete", "none"]
type Outcome = Literal["pass", "fail", "blocked", "not_run"]


class Phase(StrEnum):
    PLANNING = "planning"
    REVIEWING = "reviewing"
    APPLYING = "applying"
    FINISHED = "finished"
    CANCELLED = "cancelled"


ACTIVE_PHASES = frozenset({Phase.PLANNING, Phase.REVIEWING, Phase.APPLYING})


class ReleaseStage(StrEnum):
    """Where one release of a run is: checked, looked up, planned, or imported."""

    QUEUED = "queued"
    HASHING = "hashing"
    CHECKING = "checking"
    SCANNING = "scanning"
    LOOKING_UP = "looking_up"
    PREPARING = "preparing"
    PLANNED = "planned"
    IMPORTING = "importing"
    IMPORTED = "imported"
    SKIPPED = "skipped"
    ERROR = "error"


class Request(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class FolderRow(BaseModel):
    """A release folder, or a folder that is not one, and its plan's state."""

    id: str
    name: str
    not_utf8: bool
    raw_name: str | None
    state: FolderState
    reason: str


class FolderList(BaseModel):
    folder: str
    rows: list[FolderRow]


class FindingView(BaseModel):
    """A check's finding on one file, by the file's path in its release."""

    severity: Severity
    path: str
    detail: str


class ComponentView(BaseModel):
    """A component's outcome for one release, and the override that it takes.

    ``detail`` is a failure's reason, or the component that blocks this one.
    """

    name: str
    label: str
    outcome: Outcome
    detail: str
    findings: list[FindingView]
    control: Control
    suggestion: str | None
    overridden: bool
    justification: str


type FileKind = Literal["audio", "image", "note", "other"]


class FolderFileView(BaseModel):
    """A file of a folder: its path in the folder, its size in bytes, and its kind."""

    path: str
    size: int
    kind: FileKind


class CachedMatchView(BaseModel):
    """The best candidate of a cached match, and the library folder it would get."""

    candidate: str
    similarity: float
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
    reason: str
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


class ReplacementView(BaseModel):
    """The album that the import replaces, and where its folder goes."""

    album: str
    folder: str
    moved_to: str | None
    kept_in_place: bool


class PreviewView(BaseModel):
    """Every change that importing a ready release makes.

    ``shared_with`` names the other releases of the run whose album folder is this
    one's, whose names the import settles.
    """

    files: list[FilePreviewView]
    fields: list[LibraryFieldView]
    images: ImagesView
    replacement: ReplacementView | None
    shared_with: list[str]


class ProposalView(BaseModel):
    value: str
    source: str


class ChoiceView(BaseModel):
    category: str
    genres: list[str]
    replace: bool
    include: bool


class ReleaseView(BaseModel):
    id: str
    name: str
    not_utf8: bool
    raw_name: str | None
    path: str
    section: Section
    reason: str
    components: list[ComponentView]
    match: str | None
    others: list[str]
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


class SummaryView(BaseModel):
    imported: int
    refused: list[str]
    failed: list[str]
    interrupted: bool


class RunView(BaseModel):
    # Every field is in each response, so the generated client types none optional.
    model_config: ClassVar[ConfigDict] = ConfigDict(
        json_schema_serialization_defaults_required=True
    )

    id: str
    phase: Phase
    # Why the last command did not take effect, such as a held lock.
    error: str | None = None
    # The searched sources, as "A or B".
    sources: str = ""
    manual: bool = False
    releases: list[ReleaseView] = Field(default_factory=list[ReleaseView])
    genre_options: list[GenreOption] = Field(default_factory=list[GenreOption])
    category_options: list[str] = Field(default_factory=list[str])
    added_genres: list[str] = Field(default_factory=list[str])
    summary: SummaryView | None = None
    # The description of the last bulk change, while Undo can restore it.
    undo: str | None = None


class ReleaseProgressView(BaseModel):
    """A release's stage, and its files done of its files in that stage."""

    id: str
    stage: ReleaseStage
    done: int
    total: int


class ProgressView(BaseModel):
    phase: str
    unit: str
    files_done: int
    files_total: int
    bytes_done: int
    bytes_total: int
    oldest: str | None
    oldest_age_seconds: float
    releases: list[ReleaseProgressView]


class LogLines(BaseModel):
    start: int
    lines: list[str]


class StartRun(Request):
    releases: Annotated[list[str], Field(min_length=1)]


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
    genres: list[str]
    replace: bool
    include: bool


class BatchOverride(Request):
    """An override of ``check`` on each of ``releases``, with one justification."""

    check: str
    enabled: bool
    justification: str = ""
    releases: Annotated[list[str], Field(min_length=1)]


class BatchRequest(Request):
    """The overrides, then one change to the choice of each of ``releases``.

    A field that is unset changes nothing. Removed genres go first; added genres
    join the genres that remain.
    """

    releases: list[str] = Field(default_factory=list[str])
    overrides: list[BatchOverride] = Field(default_factory=list[BatchOverride])
    category: str | None = None
    add_genres: list[str] = Field(default_factory=list[str])
    remove_genres: list[str] = Field(default_factory=list[str])
    replace: bool | None = None
    include: bool | None = None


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


class AppearanceView(BaseModel):
    theme: Theme
    appearance: Appearance
