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
from spend_memory.storage.repository import (
    ImportRepositoryError,
    ImportResult,
    holds_only_demo_data,
)

router = APIRouter()

_IMPORT_ERRORS = {
    "document_too_large": (413, "The document is too large."),
    "unsafe_filename": (422, "The filename is not valid."),
    "unsupported_mime_type": (422, "This file type is not supported."),
    "mime_type_mismatch": (422, "The file type does not match its contents."),
    "unsupported_document": (422, "This document is not supported."),
    "unsupported": (422, "This statement layout is not supported yet."),
    "no_transaction_table": (
        422,
        "We could not find a transaction table with a date and amount column in this file.",
    ),
    "no_transactions": (422, "We found the transaction table, but it has no transactions."),
    "rows_unreadable": (
        422,
        "Too many rows had a date or amount we could not read, so nothing was imported.",
    ),
    "currency_not_found": (
        422,
        "This statement does not say which currency it uses. Choose it to continue.",
    ),
    "unknown_currency": (422, "That currency is not supported."),
    "direction_not_found": (
        422,
        "The amounts do not show which are money in and which are money out.",
    ),
    "year_not_found": (422, "The dates have no year, and the statement does not show one."),
    "scan_unreadable": (
        422,
        "This scan has no readable text. Try a sharper scan or the bank's original PDF.",
    ),
    "scan_too_long": (422, "This scan has too many pages. Split it and import each part."),
    "ocr_unavailable": (503, "Reading scans needs Tesseract, which is not installed."),
    "ocr_failed": (
        422,
        "Something went wrong while reading this scan. Try again, or use the bank's original PDF.",
    ),
    "malformed": (422, "This file is damaged or is not a statement we can read."),
    "invalid_pdf": (422, "This PDF is damaged and could not be opened."),
    "encrypted": (422, "This PDF is locked. Save a copy without protection and import that."),
    "ambiguous": (422, "We could not tell what kind of statement this is."),
    "transaction_limit": (
        422,
        "This file has too many transactions. Import a shorter period at a time.",
    ),
    "resource_limit": (422, "This file needs too much memory to read. Import a smaller part."),
    "pdf_page_limit": (422, "This PDF has too many pages. Split it and import each part."),
    "pdf_object_limit": (422, "This PDF is too complex to read. Split it and import each part."),
    "pdf_page_dimensions": (422, "This PDF has pages that are too large to read."),
    "pdf_preflight_timeout": (422, "This PDF took too long to open. Try importing fewer pages."),
    "time_limit": (422, "This file took too long to read. Try importing fewer pages."),
    "demo_workspace": (409, "Clear the synthetic demo before importing your own statement."),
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
    currency: Annotated[str | None, Form()] = None,
) -> ImportResponse:
    document = file.file.read()

    def run_import() -> ImportResult:
        if holds_only_demo_data(settings.database_path):
            raise ImportRepositoryError("demo_workspace")
        return service.import_document(
            document=document,
            filename=file.filename or "",
            declared_mime_type=file.content_type or "",
            **({"password": password} if password else {}),
            **({"currency": currency} if currency else {}),
        )

    return _import_and_refresh(settings, refresh, run_import)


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
    currency: Annotated[str | None, Form()] = None,
) -> ImportResponse:
    return _import_and_refresh(
        settings,
        refresh,
        lambda: service.reprocess_document(
            document_id,
            **({"password": password} if password else {}),
            **({"currency": currency} if currency else {}),
        ),
    )
