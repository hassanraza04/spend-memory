from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile

from spend_memory.api.contracts import ImportInspectionResponse, ImportResponse
from spend_memory.api.dependencies import (
    LocalSettings,
    get_ingestion_service,
    get_local_settings,
    get_local_workspace_refresh,
)
from spend_memory.api.errors import ApiError
from spend_memory.ingestion.service import IngestionService
from spend_memory.local_refresh import LocalRefreshError, LocalWorkspaceRefresh
from spend_memory.storage.database import workspace_job
from spend_memory.storage.repository import ImportRepositoryError, ImportResult

router = APIRouter()

_IMPORT_ERRORS = {
    "document_too_large": (413, "The document is too large."),
    "unsafe_filename": (422, "The filename is not valid."),
    "unsupported_mime_type": (422, "This file type is not supported."),
    "mime_type_mismatch": (422, "The file type does not match its contents."),
    "unsupported_document": (422, "This document is not supported."),
    "unsupported": (422, "This statement layout is not supported yet."),
    "import_not_found": (404, "The import was not found."),
    "storage_failed": (409, "The stored document is not available."),
    "password_required": (422, "This PDF is password-protected. Enter its password to continue."),
    "invalid_password": (422, "That PDF password is incorrect."),
}


def _response(result) -> ImportResponse:
    return ImportResponse(
        document_id=result.document_id,
        run_id=result.run_id,
        transaction_count=result.transaction_count,
        was_already_imported=result.was_already_imported,
        parser_id=result.parser_id,
        parser_version=result.parser_version,
    )


def _import_and_refresh(
    settings: LocalSettings,
    refresh: LocalWorkspaceRefresh,
    run_import: Callable[[], ImportResult],
) -> ImportResponse:
    with workspace_job(settings.database_path):
        try:
            result = run_import()
        except ImportRepositoryError as error:
            status_code, message = _IMPORT_ERRORS.get(
                error.code, (422, "The document could not be imported.")
            )
            raise ApiError(error.code, message, status_code) from None
        try:
            refresh.refresh()
        except LocalRefreshError:
            raise ApiError(
                "local_refresh_failed",
                "The statement was saved, but local activity could not be refreshed.",
                503,
            ) from None
    return _response(result)


@router.post("/imports", response_model=ImportResponse, status_code=201)
def import_document(
    file: Annotated[UploadFile, File()],
    service: Annotated[IngestionService, Depends(get_ingestion_service)],
    refresh: Annotated[LocalWorkspaceRefresh, Depends(get_local_workspace_refresh)],
    settings: Annotated[LocalSettings, Depends(get_local_settings)],
    password: Annotated[str | None, Form()] = None,
) -> ImportResponse:
    document = file.file.read()
    return _import_and_refresh(
        settings,
        refresh,
        lambda: service.import_document(
            document=document,
            filename=file.filename or "",
            declared_mime_type=file.content_type or "",
            **({"password": password} if password else {}),
        ),
    )


@router.get("/imports/{document_id}", response_model=ImportInspectionResponse)
def inspect_import(
    document_id: UUID,
    service: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> ImportInspectionResponse:
    inspection = service.inspect_document(document_id)
    if inspection is None:
        raise ApiError("import_not_found", "The import was not found.", 404)
    return ImportInspectionResponse(**inspection.__dict__)


@router.post("/imports/{document_id}/reprocess", response_model=ImportResponse, status_code=201)
def reprocess_import(
    document_id: UUID,
    service: Annotated[IngestionService, Depends(get_ingestion_service)],
    refresh: Annotated[LocalWorkspaceRefresh, Depends(get_local_workspace_refresh)],
    settings: Annotated[LocalSettings, Depends(get_local_settings)],
    password: Annotated[str | None, Form()] = None,
) -> ImportResponse:
    return _import_and_refresh(
        settings,
        refresh,
        lambda: service.reprocess_document(
            document_id,
            **({"password": password} if password else {}),
        ),
    )
