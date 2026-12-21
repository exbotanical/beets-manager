from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.fs import FileStamp
from music_manager_runtime.scan import ScannedFile

from beets_manager.core.releases.release import Release
from beets_manager.interfaces.web.covers import MAX_COVER_BYTES, CoverImage, read_cover
from beets_manager.interfaces.web.labels import release_key
from tests.interfaces.cli.albums import JPEG, PNG, AlbumFolder, release
from tests.interfaces.web.harness import WebHarness

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from httpx2 import Response

    from tests.beets_env import BeetsEnv

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
# A lossless one-pixel WebP image.
WEBP = bytes.fromhex(
    "524946461c000000574542505650384c0f0000002f000000000710058cfe0722a2ff0100"
)


@pytest.fixture
def web(beets_env: BeetsEnv, tmp_path: Path) -> WebHarness:
    return WebHarness(beets_env, tmp_path)


def _cover(web: WebHarness, release_id: str) -> Response:
    with web.client(web.services()) as client:
        return client.get(f"/api/releases/{release_id}/cover")


def _folder(
    web: WebHarness, images: dict[str, bytes], others: tuple[str, ...] = ()
) -> Path:
    folder = AlbumFolder(web.downloads / "one", DRUMMING, images=images, others=others)
    return web.write(folder)


def test_the_cover_is_the_first_image_by_name(web: WebHarness) -> None:
    folder = _folder(web, {"scan.jpg": JPEG, "folder.png": PNG})
    response = _cover(web, release_key(folder))
    assert (
        response.status_code,
        response.headers["content-type"],
        response.content,
        response.headers["x-content-type-options"],
        response.headers["cross-origin-resource-policy"],
    ) == (200, "image/png", PNG + b"folder.png", "nosniff", "same-origin")


@pytest.mark.parametrize(
    ("name", "content", "media_type"),
    [
        ("cover.jpg", PNG, "image/png"),
        ("cover.jpg", JPEG, "image/jpeg"),
        ("cover.webp", WEBP, "image/webp"),
    ],
    ids=["png-named-jpg", "jpeg", "webp"],
)
def test_the_media_type_comes_from_the_content(
    web: WebHarness, name: str, content: bytes, media_type: str
) -> None:
    folder = _folder(web, {})
    _ = (folder / name).write_bytes(content)
    response = _cover(web, release_key(folder))
    assert (
        response.status_code,
        response.headers["content-type"],
        response.content,
    ) == (200, media_type, content)


def test_a_cover_over_16_mib_is_passed_over(web: WebHarness) -> None:
    folder = _folder(web, {"folder.png": PNG})
    with (folder / "cover.jpg").open("wb") as large:
        _ = large.write(JPEG)
        _ = large.truncate(MAX_COVER_BYTES + 1)
    response = _cover(web, release_key(folder))
    assert response.content == PNG + b"folder.png"


def test_a_candidate_that_no_longer_exists_is_passed_over(tmp_path: Path) -> None:
    folder = tmp_path / "release"
    folder.mkdir()
    present = folder / "folder.png"
    _ = present.write_bytes(PNG)
    stamp = FileStamp.of(present)
    files = (ScannedFile(folder / "cover.jpg", stamp), ScannedFile(present, stamp))
    cover = read_cover(Release(folder, files), frozenset({"jpg", "png"}))
    assert cover == CoverImage(PNG, "image/png")


def _no_image(web: WebHarness) -> str:
    return release_key(_folder(web, {}))


def _not_an_image(web: WebHarness) -> str:
    return release_key(_folder(web, {}, ("cover.jpg",)))


def _outside_the_folder(web: WebHarness) -> str:
    folder = _folder(web, {})
    outside = web.root / "outside.png"
    _ = outside.write_bytes(PNG + b"x")
    (folder / "cover.png").symlink_to(outside)
    return release_key(folder)


def _unknown_release(web: WebHarness) -> str:
    _ = _folder(web, {"cover.jpg": JPEG})
    return release_key(web.root / "elsewhere")


@pytest.mark.parametrize(
    "release_of",
    [_no_image, _not_an_image, _outside_the_folder, _unknown_release],
    ids=["no-image", "not-an-image", "outside-the-folder", "unknown-release"],
)
def test_a_release_without_a_servable_cover_gets_404(
    web: WebHarness, release_of: Callable[[WebHarness], str]
) -> None:
    assert _cover(web, release_of(web)).status_code == 404


@pytest.mark.parametrize("release_id", ["cover.jpg", "A" * 64, "0" * 63])
def test_a_cover_id_is_a_sha256(web: WebHarness, release_id: str) -> None:
    _ = _folder(web, {"cover.jpg": JPEG})
    assert _cover(web, release_id).status_code == 422


def test_a_path_in_the_request_reaches_no_file(web: WebHarness) -> None:
    _ = _folder(web, {"cover.jpg": JPEG})
    response = _cover(web, "%2e%2e%2f%2e%2e%2fetc%2fpasswd")
    assert (response.status_code, response.headers["content-type"]) == (
        404,
        "application/json",
    )
