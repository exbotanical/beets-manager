from typing import TYPE_CHECKING

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

LOOPBACK_HOSTS = ("127.0.0.1", "localhost")
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
JSON_MEDIA_TYPE = "application/json"
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self';"
    " img-src 'self' data:; connect-src 'self'; object-src 'none';"
    " base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
)
FOREIGN_ORIGIN = "the request does not come from the web app's own page"
NOT_JSON = f"the request body must be {JSON_MEDIA_TYPE}"


def own_hosts(host: str) -> tuple[str, ...]:
    """Return the names that the web app serves: each loopback name, and ``host``."""
    return (*LOOPBACK_HOSTS, host)


def own_origins(port: int, host: str) -> frozenset[str]:
    """Return the origins of the web app's own page.

    The page is the app's own at ``port`` on each name of ``own_hosts``, and at
    ``host`` on port 80, where a proxy serves the app.
    """
    direct = (f"http://{name}:{port}" for name in own_hosts(host))
    return frozenset((*direct, f"http://{host}"))


class RequestGuard:
    """Refuses a request that changes state unless the app's own page sent it as JSON.

    A request of another origin gets 403, and one whose body is not JSON gets 415.
    """

    def __init__(self, app: ASGIApp, origins: frozenset[str]) -> None:
        self.app: ASGIApp = app
        self.origins: frozenset[str] = origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or Request(scope).method not in UNSAFE_METHODS:
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if headers.get("origin") not in self.origins:
            await JSONResponse({"detail": FOREIGN_ORIGIN}, 403)(scope, receive, send)
            return
        media_type = headers.get("content-type", "").partition(";")[0].strip()
        if media_type.lower() != JSON_MEDIA_TYPE:
            await JSONResponse({"detail": NOT_JSON}, 415)(scope, receive, send)
            return
        await self.app(scope, receive, send)


class SecurityHeaders:
    """Adds the content security policy to every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_policy(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["content-security-policy"] = CSP
            await send(message)

        await self.app(scope, receive, send_with_policy)
