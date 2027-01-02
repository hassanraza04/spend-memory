import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from os import environ
from pathlib import Path
from threading import Thread
from urllib.parse import urlparse, urlsplit

import uvicorn
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from spend_memory.api import legacy_router, router
from spend_memory.api.dependencies import LocalSettings, load_local_settings
from spend_memory.api.errors import (
    ApiError,
    api_error_handler,
    http_error_handler,
    unexpected_error_handler,
    validation_error_handler,
)
from spend_memory.local_refresh import LocalWorkspaceRefresh
from starlette.exceptions import HTTPException

LOCAL_API_HOST = "127.0.0.1"
LOCAL_API_PORT = 8000
LOCAL_WEB_ORIGINS = {"http://127.0.0.1:3000", "http://localhost:3000"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def configured_web_origins() -> set[str]:
    configured = environ.get("SPEND_MEMORY_ALLOWED_WEB_ORIGIN")
    if configured is None:
        return LOCAL_WEB_ORIGINS

    parsed = urlparse(configured)
    if parsed.scheme != "http" or parsed.hostname not in LOCAL_HOSTS:
        raise ValueError("SPEND_MEMORY_ALLOWED_WEB_ORIGIN must be a local web origin")
    return {*LOCAL_WEB_ORIGINS, configured}


def configured_hosts() -> set[str]:
    configured = environ.get("SPEND_MEMORY_ALLOWED_HOST")
    return LOCAL_HOSTS if configured is None else {*LOCAL_HOSTS, configured.lower()}


def _is_trusted_host(header: str, trusted_hosts: set[str]) -> bool:
    try:
        return urlsplit(f"//{header}").hostname in trusted_hosts
    except ValueError:
        return False


def prepare_workspace(database_path: Path) -> None:
    try:
        workspace = LocalWorkspaceRefresh(database_path)
        if workspace.prepare():
            workspace.refresh()  # New rules can change which entries count.
    except Exception:  # noqa: BLE001 - the next import retries and reports failure
        logging.getLogger(__name__).warning("The local workspace could not be prepared.")


@asynccontextmanager
async def prepare_workspace_on_startup(app: FastAPI) -> AsyncIterator[None]:
    """Build the analytics views in the background so the first import is quick."""
    Thread(
        target=prepare_workspace, args=(app.state.settings.database_path,), daemon=True
    ).start()
    yield


def create_app(
    database_path: Path,
    data_directory: Path,
    allowed_web_origins: set[str] | None = None,
) -> FastAPI:
    app = FastAPI(title="Spend Memory API", lifespan=prepare_workspace_on_startup)
    app.state.settings = LocalSettings(database_path, data_directory, data_directory.parent)
    trusted_web_origins = allowed_web_origins or LOCAL_WEB_ORIGINS
    trusted_hosts = configured_hosts()

    @app.middleware("http")
    async def reject_cross_origin_mutations(request, call_next):
        if (
            request.method in {"POST", "PATCH", "DELETE"}
            and (origin := request.headers.get("origin")) is not None
            and origin not in trusted_web_origins
        ):
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "cross_origin_request",
                        "message": "This local request is not allowed.",
                        "details": [],
                    }
                },
            )
        return await call_next(request)

    @app.middleware("http")
    async def reject_untrusted_hosts(request, call_next):
        # The web app proxies here and keeps the browser's host in X-Forwarded-Host.
        hosts = [request.headers.get("host", "")]
        if (forwarded_host := request.headers.get("x-forwarded-host")) is not None:
            hosts.append(forwarded_host)
        if not all(_is_trusted_host(host, trusted_hosts) for host in hosts):
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "untrusted_host",
                        "message": "This local request is not allowed.",
                        "details": [],
                    }
                },
            )
        return await call_next(request)

    app.include_router(legacy_router)
    app.include_router(router)
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(HTTPException, http_error_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)
    return app


settings = load_local_settings()
app = create_app(
    settings.database_path,
    settings.data_directory,
    configured_web_origins(),
)


def run_local_api() -> None:
    uvicorn.run(app, host=LOCAL_API_HOST, port=LOCAL_API_PORT)


if __name__ == "__main__":
    run_local_api()
