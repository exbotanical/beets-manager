from typing import TYPE_CHECKING

import pytest

from beets_manager.interfaces.web.app import PAGES
from beets_manager.interfaces.web.pages import MAX_PREFIX_LENGTH, PREFIX_HEADER
from tests.interfaces.web.harness import INDEX, WebHarness

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient

    from tests.beets_env import BeetsEnv

LONGEST = "/" + "a" * (MAX_PREFIX_LENGTH - 1)


@pytest.fixture
def client(beets_env: BeetsEnv, tmp_path: Path) -> TestClient:
    web = WebHarness(beets_env, tmp_path)
    return web.client(web.services())


def _page_at(base: str) -> str:
    return INDEX.replace('<base href="/" />', f'<base href="{base}" />')


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize(
    ("prefix", "base"),
    [
        (None, "/"),
        ("/music", "/music/"),
        ("/apps/beets-manager", "/apps/beets-manager/"),
        ("/a.b/c_d/~e", "/a.b/c_d/~e/"),
        ("/...", "/.../"),
        (LONGEST, f"{LONGEST}/"),
        ("", "/"),
        ("/", "/"),
        ("music", "/"),
        ("/music/", "/"),
        ("//evil.example", "/"),
        ("https://evil.example", "/"),
        ("/a/../b", "/"),
        ("/a/./b", "/"),
        ("/..", "/"),
        ("/.", "/"),
        ('/music"><script>alert(1)</script>', "/"),
        ("/music' onload='alert(1)", "/"),
        ("/a%2Fb", "/"),
        ("/a b", "/"),
        (f"{LONGEST}a", "/"),
    ],
)
def test_a_page_s_base_is_the_forwarded_prefix_when_it_is_a_path(
    client: TestClient, path: str, prefix: str | None, base: str
) -> None:
    headers = {} if prefix is None else {PREFIX_HEADER: prefix}
    assert client.get(path, headers=headers).text == _page_at(base)


@pytest.mark.parametrize("path", ["/settings/", "/api/folders/"])
def test_a_path_with_a_trailing_slash_is_not_redirected(
    client: TestClient, path: str
) -> None:
    response = client.get(path, follow_redirects=False)
    assert (response.status_code, "location" in response.headers) == (404, False)
