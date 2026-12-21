import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from beets_manager.interfaces.web.covers import covers_router
from beets_manager.interfaces.web.folders import folders_router
from beets_manager.interfaces.web.runs import runs_router
from beets_manager.interfaces.web.security import (
    LOOPBACK_HOSTS,
    RequestGuard,
    SecurityHeaders,
)
from beets_manager.interfaces.web.settings import settings_router

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from pathlib import Path

    from fastapi.routing import APIRoute

    from beets_manager.interfaces.web.services import Services

# The paths of the pages, each of which the single-page app routes.
PAGES = ("/", "/run/review", "/settings")


def create_app(services: Services, static: Path, origins: frozenset[str]) -> FastAPI:
    """Return the web app: its API, and the built pages in ``static``.

    The middleware refuses a Host other than a loopback name, refuses a request
    that changes state from an origin not in ``origins`` or without a JSON body,
    and adds the content security policy to every response, those refusals
    included.
    """

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        yield
        await asyncio.to_thread(services.runs.close)

    app = FastAPI(
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        # The generated client names each function by its operation ID.
        generate_unique_id_function=_operation_id,
    )
    app.add_middleware(RequestGuard, origins=origins)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOOPBACK_HOSTS)
    app.add_middleware(SecurityHeaders)
    app.include_router(folders_router(services))
    app.include_router(runs_router(services))
    app.include_router(settings_router(services))
    app.include_router(covers_router(services))
    app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")
    index = static / "index.html"

    def page() -> FileResponse:
        return FileResponse(index)

    for path in PAGES:
        app.add_api_route(path, page, methods=["GET"], include_in_schema=False)
    return app


def _operation_id(route: APIRoute) -> str:
    return route.name
