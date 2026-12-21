import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, HTTPException, Response
from fastapi import Path as PathParam
from music_manager_runtime.errors import UsageError

from beets_manager.common.files import file_extension
from beets_manager.interfaces.web.contexts import request_context
from beets_manager.interfaces.web.folders import web_folder
from beets_manager.interfaces.web.labels import RELEASE_ID, release_key
from beets_manager.workflows.plan import select_releases

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.services import Services

# The stems that name a release's cover, in the order they are preferred.
COVER_STEMS = ("cover", "folder", "front")
MAX_COVER_BYTES = 16 * 1024 * 1024
NO_RELEASE = "web.folder has no such release"
NO_COVER = "the release has no cover image"
# CORP stops another origin's page from loading a cover, since the server admits
# any loopback caller.
COVER_HEADERS = {
    "x-content-type-options": "nosniff",
    "cross-origin-resource-policy": "same-origin",
}


@dataclass(frozen=True, slots=True)
class CoverImage:
    content: bytes
    media_type: str


def image_type(head: bytes) -> str | None:
    """Return the media type that the leading bytes of an image show, if any."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def cover_candidates(release: Release, extensions: frozenset[str]) -> list[Path]:
    """Return the release's image files, the cover names first, then the shallowest."""

    def order(path: Path) -> tuple[int, int, bytes]:
        stem = path.stem.lower()
        rank = COVER_STEMS.index(stem) if stem in COVER_STEMS else len(COVER_STEMS)
        depth = len(path.relative_to(release.path).parts)
        return rank, depth, os.fsencode(path)

    images = [f.path for f in release.files if file_extension(f.path) in extensions]
    return sorted(images, key=order)


def read_cover(release: Release, extensions: frozenset[str]) -> CoverImage | None:
    """Return the first candidate that lies in the release folder and is an image.

    A candidate is resolved through symbolic links, so a link that leaves the
    folder is skipped.
    """
    root = release.path.resolve()
    for path in cover_candidates(release, extensions):
        try:
            resolved = path.resolve(strict=True)
        except OSError:
            continue
        if not resolved.is_relative_to(root):
            continue
        if resolved.stat().st_size > MAX_COVER_BYTES:
            continue
        content = resolved.read_bytes()
        media = image_type(content[:12])
        if media is not None:
            return CoverImage(content, media)
    return None


def covers_router(services: Services) -> APIRouter:
    router = APIRouter()

    @router.get(
        "/api/releases/{release}/cover",
        response_class=Response,
        responses={
            200: {"content": {"image/jpeg": {}, "image/png": {}, "image/webp": {}}},
            404: {"description": NO_COVER},
        },
    )
    def get_cover(release: Annotated[str, PathParam(pattern=RELEASE_ID)]) -> Response:
        """Return the cover image of the release of web.folder named ``release``."""
        settings = services.settings.load()
        folder = web_folder(settings)
        with request_context(services, settings) as context:
            try:
                selection = select_releases(context, [folder], ())
            except UsageError as error:
                raise HTTPException(409, str(error)) from None
        found = next(
            (r for r in selection.releases if release_key(r.path) == release), None
        )
        if found is None:
            raise HTTPException(404, NO_RELEASE)
        cover = read_cover(found, settings.check.image_extensions)
        if cover is None:
            raise HTTPException(404, NO_COVER)
        return Response(
            cover.content, media_type=cover.media_type, headers=COVER_HEADERS
        )

    return router
