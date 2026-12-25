from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal, assert_never

from music_manager_runtime.config import FrozenModel
from pydantic import Field

from beets_manager.common.files import file_extension
from beets_manager.common.stored_paths import StoredPath
from beets_manager.core.discs.crcs import disc_crcs
from beets_manager.core.discs.databases import DiscDatabaseError, ctdb_toc
from beets_manager.core.discs.evidence import (
    Answer,
    Evidence,
    Unanswered,
    accuraterip_evidence,
    answer_text,
    ctdb_evidence,
)
from beets_manager.core.discs.layouts import disc_layout

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from beets_manager.core.discs.crcs import Decode, DiscCrcs
    from beets_manager.core.discs.databases import DiscDatabases
    from beets_manager.core.releases.release import Release


class Unverifiable(FrozenModel):
    """The disc's CRCs could not be computed; ``problem`` says why."""

    kind: Literal["unverifiable"] = "unverifiable"
    problem: str


class Answers(FrozenModel):
    """What CTDB and AccurateRip say of the disc's tracks."""

    kind: Literal["answers"] = "answers"
    ctdb: Answer
    accuraterip: Answer


type DiscEvidence = Annotated[Unverifiable | Answers, Field(discriminator="kind")]


class DiscCheck(FrozenModel):
    """The disc databases' verdict on one disc of a release.

    ``folder`` is the disc's folder in its release, and ``evidence`` the databases'
    evidence, or why they could not verify the disc.
    """

    folder: StoredPath
    verified: bool
    evidence: DiscEvidence


def evidence_text(evidence: DiscEvidence) -> str:
    """Return the text that override records and the CLI give ``evidence``."""
    match evidence:
        case Unverifiable(problem=problem):
            return problem
        case Answers(ctdb=ctdb, accuraterip=accuraterip):
            return f"{answer_text(ctdb)}; {answer_text(accuraterip)}"
        case _:
            assert_never(evidence)


@dataclass(frozen=True, slots=True)
class Verified:
    """A disc's verdict; one is not ``durable`` when a database did not answer."""

    check: DiscCheck
    durable: bool = True


@dataclass(frozen=True, slots=True)
class DiscVerifier:
    """Verifies a disc's audio files by the CRCs of AccurateRip and CTDB.

    A disc is the audio files directly in one folder of a release. The disc is
    verified when either database confirms every track; ``decoder`` returns the
    decoder of the audio files, which it resolves on first use.
    """

    decoder: Callable[[], Decode]
    databases: DiscDatabases
    audio_extensions: frozenset[str]

    def verify(self, release: Release, folder: Path) -> Verified:
        directory = release.path / folder
        files = [scanned.path for scanned in release.files]
        here = [path for path in files if path.parent == directory]
        audio = [p for p in here if file_extension(p) in self.audio_extensions]
        crcs = disc_crcs(disc_layout(here, audio), self.decoder())
        if isinstance(crcs, str):
            evidence = Unverifiable(problem=crcs)
            return Verified(DiscCheck(folder=folder, verified=False, evidence=evidence))
        ctdb, ctdb_answered = self._ctdb(crcs)
        accuraterip, accuraterip_answered = self._accuraterip(crcs)
        verified = ctdb.confirmed or accuraterip.confirmed
        check = DiscCheck(
            folder=folder,
            verified=verified,
            evidence=Answers(ctdb=ctdb.answer, accuraterip=accuraterip.answer),
        )
        answered = ctdb_answered and accuraterip_answered
        return Verified(check, durable=verified or answered)

    def _ctdb(self, crcs: DiscCrcs) -> tuple[Evidence, bool]:
        try:
            entries = self.databases.ctdb(crcs.toc)
        except DiscDatabaseError as error:
            return Evidence(confirmed=False, answer=_unanswered(error)), False
        return ctdb_evidence(ctdb_toc(crcs.toc), crcs.tracks, entries), True

    def _accuraterip(self, crcs: DiscCrcs) -> tuple[Evidence, bool]:
        try:
            entries = self.databases.accuraterip(crcs.toc)
        except DiscDatabaseError as error:
            return Evidence(confirmed=False, answer=_unanswered(error)), False
        return accuraterip_evidence(crcs.tracks, entries), True


def _unanswered(error: DiscDatabaseError) -> Answer:
    return Unanswered(message=str(error))
