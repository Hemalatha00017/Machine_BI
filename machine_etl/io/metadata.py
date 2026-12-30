"""Structured metadata returned by the CSV ingestion layer."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from machine_etl.io.column_resolver import ResolvedColumns
from machine_etl.schemas.contracts import NormalizedSchema


@dataclass(frozen=True)
class FileIngestionReport:
    """Per-file ingestion outcome and diagnostics."""

    source_file: str
    header_row: int
    resolved_columns: ResolvedColumns
    machine_name: str
    machine_key: str
    rows_read: int
    rows_kept: int
    error: str | None = None

    @property
    def success(self) -> bool:
        return self.error is None and self.rows_kept > 0


@dataclass(frozen=True)
class IngestionResult:
    """Combined output from processing multiple CSV files."""

    dataframe: NormalizedSchema
    processed_files: tuple[str, ...]
    skipped_files: tuple[str, ...]
    file_reports: tuple[FileIngestionReport, ...]
