import hashlib
import re
from http import HTTPStatus
from typing import TYPE_CHECKING

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The responses that the browser keeps and asks for again with If-None-Match: the
# folders, the queue, a job, a cover, and the theme's stylesheet.
REVALIDATED_PATHS = (
    "folders",
    "queue",
    "jobs/[0-9a-f]{32}",
    "releases/[^/]+/cover",
    r"appearance/theme\.css",
)
REVALIDATED = re.compile(rf"/api/(?:{'|'.join(REVALIDATED_PATHS)})")
REVALIDATE = "no-cache"


class EntityTags:
    """Gives each 200 response to a GET of a path that ``paths`` matches an ETag.

    The tag is a hash of the response's body; Cache-Control has the browser ask
    again before each use, and a request whose If-None-Match names the tag gets
    304 without a body.
    """

    def __init__(self, app: ASGIApp, paths: re.Pattern[str] = REVALIDATED) -> None:
        self.app: ASGIApp = app
        self.paths: re.Pattern[str] = paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._revalidated(Request(scope)):
            await self.app(scope, receive, send)
            return
        start: Message = {}
        body = bytearray()

        async def buffered(message: Message) -> None:
            match message:
                case {"type": "http.response.start"}:
                    start.update(message)
                    return
                case {"body": bytes() as chunk}:
                    body.extend(chunk)
                case _:
                    pass
            if not message.get("more_body", False):
                await _answer(Headers(scope=scope), start, bytes(body), send)

        await self.app(scope, receive, buffered)

    def _revalidated(self, request: Request) -> bool:
        return request.method == "GET" and bool(self.paths.fullmatch(request.url.path))


async def _answer(request: Headers, start: Message, body: bytes, send: Send) -> None:
    """Send the response, with its tag, or 304 when the request names the tag."""
    if start.get("status") != HTTPStatus.OK:
        await send(start)
        await send({"type": "http.response.body", "body": body})
        return
    tag = f'"{hashlib.blake2b(body, digest_size=16).hexdigest()}"'
    headers = MutableHeaders(scope=start)
    headers["etag"] = tag
    headers["cache-control"] = REVALIDATE
    if tag in _named(request.get("if-none-match", "")):
        kept = [(k, v) for k, v in headers.raw if k not in _BODY_HEADERS]
        await send(
            {
                "type": "http.response.start",
                "status": HTTPStatus.NOT_MODIFIED.value,
                "headers": kept,
            }
        )
        await send({"type": "http.response.body", "body": b""})
        return
    await send(start)
    await send({"type": "http.response.body", "body": body})


_BODY_HEADERS = frozenset({b"content-length", b"content-type"})


def _named(header: str) -> set[str]:
    """Return the tags that an If-None-Match header names, weak or strong."""
    return {tag.strip().removeprefix("W/") for tag in header.split(",")}
