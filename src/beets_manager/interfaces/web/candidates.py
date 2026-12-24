from typing import TYPE_CHECKING

from beets_manager.core.albums.proposals import candidate_summary
from beets_manager.interfaces.web.labels import text_label
from beets_manager.interfaces.web.models import CandidateView

if TYPE_CHECKING:
    from beets_manager.core.library.backend import Candidate


def candidate_view(match: Candidate) -> CandidateView:
    return CandidateView(
        summary=text_label(candidate_summary(match)),
        similarity=match.similarity,
        source=text_label(match.source),
        release_id=text_label(match.release_id),
    )
