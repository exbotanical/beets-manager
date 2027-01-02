import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from beets_manager.interfaces.web.appearance.routes import appearance_router
from beets_manager.interfaces.web.caching import EntityTags
from beets_manager.interfaces.web.covers import covers_router
from beets_manager.interfaces.web.folders import folders_router
from beets_manager.interfaces.web.jobs import jobs_router
from beets_manager.interfaces.web.pages import (
    PREFIX_HEADER,
    forwarded_prefix,
    with_base,
)
from beets_manager.interfaces.web.security import RequestGuard, SecurityHeaders
from beets_manager.interfaces.web.settings import settings_router

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence
    from pathlib import Path

    from fastapi.routing import APIRoute

    from beets_manager.interfaces.web.services import Services

# The paths of the pages, each of which the single-page app routes.
PAGES = ("/", "/review", "/settings")


def create_app(
    services: Services,
    static: Path,
    origins: frozenset[str],
    hosts: Sequence[str],
) -> FastAPI:
    """Return the web app: its API, and the built pages in ``static``.

    The middleware refuses a Host not in ``hosts``, refuses a request
    that changes state from an origin not in ``origins`` or without a JSON body,
    and adds the content security policy to every response, those refusals
    included. Each page's base element is at the path prefix that the
    X-Forwarded-Prefix header names, so that a proxy can serve the app below a
    path.
    """

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        yield
        await asyncio.to_thread(services.queue.close)

    app = FastAPI(
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        # The location of a redirect would lack the path prefix of a proxy.
        redirect_slashes=False,
        # The generated client names each function by its operation ID.
        generate_unique_id_function=_operation_id,
    )
    app.add_middleware(EntityTags)
    app.add_middleware(RequestGuard, origins=origins)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.add_middleware(SecurityHeaders)
    app.include_router(folders_router(services))
    app.include_router(jobs_router(services))
    app.include_router(settings_router(services))
    app.include_router(appearance_router(services))
    app.include_router(covers_router(services))
    app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")
    index = static / "index.html"

    def page(request: Request) -> HTMLResponse:
        prefix = forwarded_prefix(request.headers.get(PREFIX_HEADER))
        return HTMLResponse(with_base(index.read_text(encoding="utf-8"), prefix))

    for path in PAGES:
        app.add_api_route(path, page, methods=["GET"], include_in_schema=False)
    return app


def _operation_id(route: APIRoute) -> str:
    return route.name
