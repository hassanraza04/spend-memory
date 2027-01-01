from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from spend_memory.ingestion.registry import ParserRegistry, StatementParserError
from spend_memory.ingestion.values import CURRENCIES
from spend_memory.storage.repository import (
    ImportRepository,
    ImportRepositoryError,
    ImportResult,
)

# Browsers label a CSV by whichever program opens it, so these say nothing.
_VAGUE_MIME_TYPES = frozenset(
    {
        "",
        "application/csv",
        "application/octet-stream",
        "application/vnd.ms-excel",
        "text/plain",
        "text/x-csv",
    }
)


def _statement_mime_type(filename: str, declared_mime_type: str) -> str:
    if declared_mime_type in _VAGUE_MIME_TYPES:
        for extension, mime_type in ((".csv", "text/csv"), (".pdf", "application/pdf")):
            if filename.lower().endswith(extension):
                return mime_type
    return declared_mime_type


@dataclass(frozen=True)
class IngestionService:
    """Safe public ingress that validates documents before parser selection.

    Callers retrying a known parser result provide both ``parser_id`` and
    ``parser_version``. The service can then return an exact stored run before
    it starts an isolated parser worker.
    """

    repository: ImportRepository
    parser_registry: ParserRegistry

    def import_document(
        self,
        *,
        document: bytes,
        filename: str,
        declared_mime_type: str,
        password: str | None = None,
        currency: str | None = None,
        parser_id: str | None = None,
        parser_version: str | None = None,
    ) -> ImportResult:
        declared_mime_type = _statement_mime_type(filename, declared_mime_type)
        self.repository.validate_document(
            document=document,
            filename=filename,
            declared_mime_type=declared_mime_type,
            password=password,
        )
        if currency is not None and currency not in CURRENCIES:
            raise ImportRepositoryError("unknown_currency")
        if (parser_id is None) != (parser_version is None):
            raise ImportRepositoryError("invalid_parser_identity")
        if parser_id is not None and parser_version is not None:
            existing = self.repository.find_existing_import(
                document=document,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=parser_id,
                parser_version=parser_version,
            )
        else:
            existing = self.repository.find_retired_parser_import(
                document=document,
                filename=filename,
                declared_mime_type=declared_mime_type,
            )
        if existing is not None:
            return existing
        registry = (
            self.parser_registry.with_currency(currency) if currency else self.parser_registry
        )
        try:
            parser = registry.select_isolated(
                document,
                filename,
                password=password,
                timeout_seconds=self.repository.limits.parser_timeout_seconds,
                max_parsed_transactions=self.repository.limits.max_parsed_transactions,
                worker_cpu_limit_seconds=self.repository.limits.parser_cpu_limit_seconds,
                worker_address_space_bytes=self.repository.limits.parser_address_space_bytes,
                worker_max_open_files=self.repository.limits.parser_max_open_files,
            )
        except StatementParserError as error:
            self.repository.record_isolated_parse_error(
                document=document,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=None,
                parser_version=None,
                code=error.code.value,
            )
            raise ImportRepositoryError(error.code.value) from None
        try:
            if (
                parser_id is not None
                and (parser.parser_id != parser_id or parser.version != parser_version)
            ):
                raise ImportRepositoryError("parser_identity_mismatch")
            transactions = parser.parse(document)
            return self.repository.store_preparsed_document(
                document=document,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=parser.parser_id,
                parser_version=parser.version,
                transactions=transactions,
            )
        except StatementParserError as error:
            self.repository.record_isolated_parse_error(
                document=document,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=parser.parser_id,
                parser_version=parser.version,
                code=error.code.value,
            )
            raise ImportRepositoryError(error.code.value) from None
        finally:
            parser.close()

    def reprocess_document(
        self,
        document_id: UUID,
        *,
        password: str | None = None,
        currency: str | None = None,
    ) -> ImportResult:
        stored = self.repository.read_document_for_reprocess(document_id)
        if stored is None:
            raise ImportRepositoryError("import_not_found")
        document, filename, mime_type = stored
        return self.import_document(
            document=document,
            filename=filename,
            declared_mime_type=mime_type,
            password=password,
            currency=currency,
        )

    def inspect_document(self, document_id: UUID):
        return self.repository.inspect_document(document_id)
