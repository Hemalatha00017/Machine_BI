"""CSV file reading, header detection, and normalization."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable, Sequence

import pandas as pd

from machine_etl.config.models import AppConfig
from machine_etl.exceptions import CsvProcessingError, MachineNameMissingError
from machine_etl.io.column_resolver import ColumnResolver, ResolvedColumns
from machine_etl.io.metadata import FileIngestionReport, IngestionResult
from machine_etl.schemas.contracts import NORMALIZED_COLUMNS, NormalizedSchema
from machine_etl.transform.normalizer import MachineNameResolver
from machine_etl.utils.datetime_utils import parse_datetime_series, valid_year_bounds
from machine_etl.utils.text_utils import normalize_machine_key, normalize_machine_name

LogFn = Callable[[str], None]


def empty_normalized_dataframe() -> NormalizedSchema:
    """Return an empty dataframe with the normalized ingestion schema."""
    return pd.DataFrame(columns=list(NORMALIZED_COLUMNS))


class CSVProcessor:
    """
    Read one or more machine CSV files and produce a normalized dataframe.

    Responsibilities:
      - detect header row (scan first N rows)
      - load only required columns (memory-efficient usecols)
      - filter RecordType == "S" when column present
      - resolve machine name per file
      - preserve raw source values and parse start datetimes for filtering
      - optional single-date filter
    """

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._resolver = ColumnResolver(config.columns)
        self._name_resolver = MachineNameResolver(config.machine_names)
        self._year_min, self._year_max = valid_year_bounds(config)

    def find_header_row(self, filepath: str | Path) -> int:
        """
        Return skiprows index for the most likely header row.

        Scans the first ``header_scan_rows`` rows and picks the row with the
        highest column-match score. Ties prefer the earliest matching row.
        """
        path = Path(filepath)
        scan_limit = self._config.csv_reader.header_scan_rows
        best_skip: int | None = None
        best_score = 0

        for skip in range(scan_limit):
            try:
                sample = pd.read_csv(
                    path,
                    skiprows=skip,
                    nrows=0,
                    low_memory=False,
                )
            except Exception:
                continue
            norm_map = self._resolver.build_norm_map(list(sample.columns))
            score = self._resolver.score_header_match(norm_map)
            if score > best_score:
                best_score = score
                best_skip = skip

        if best_skip is None or best_score == 0:
            try:
                cols = pd.read_csv(path, nrows=0, low_memory=False).columns.tolist()
            except Exception:
                cols = ["<unreadable>"]
            raise CsvProcessingError(
                f"Cannot locate header row with StartDateTime and WorkingTime "
                f"in first {scan_limit} row(s) of {path.name}.\n"
                f"Columns at row 0: {cols[:15]}"
                f"{'…' if len(cols) > 15 else ''}"
            )
        return best_skip

    def _read_raw_csv(
        self,
        filepath: Path,
        header_row: int,
        resolved: ResolvedColumns,
    ) -> pd.DataFrame:
        """Single-pass CSV load for the detected header row and resolved columns."""
        return pd.read_csv(
            filepath,
            skiprows=header_row,
            usecols=resolved.usecols(),
            low_memory=False,
            dtype=str,
        )

    def _apply_record_type_filter(self, df: pd.DataFrame, resolved: ResolvedColumns) -> pd.DataFrame:
        """Keep only sheet-summary rows when RecordType column is present."""
        if not resolved.record_type or resolved.record_type not in df.columns:
            return df
        mask = (
            df[resolved.record_type]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.upper()
            == self._config.csv_reader.record_type_filter.upper()
        )
        return df.loc[mask]

    def _build_normalized_frame(
        self,
        df: pd.DataFrame,
        *,
        filepath: Path,
        resolved: ResolvedColumns,
        machine_name: str,
        machine_key: str,
        header_row: int,
    ) -> NormalizedSchema:
        """Map raw CSV columns to the normalized ingestion schema."""
        source = str(filepath.resolve())

        normalized = pd.DataFrame(index=df.index)
        normalized["source_file"] = source
        normalized["machine_name"] = machine_name
        normalized["machine_key"] = machine_key
        normalized["machine_name_raw"] = self._name_resolver.row_level_raw_names(
            df, resolved
        )
        # A file can hold several machines: use the row's own name when it is a
        # valid one, and the file-level name for blank or numeric values.
        row_names = normalized["machine_name_raw"].fillna("")
        own = (row_names.str.len() > 1) & ~row_names.str.fullmatch(r"\d+|nan")
        normalized.loc[own, "machine_name"] = row_names[own].map(normalize_machine_name)
        normalized.loc[own, "machine_key"] = row_names[own].map(normalize_machine_key)
        normalized["start_datetime_raw"] = (
            df[resolved.start_datetime].fillna("").astype(str).str.strip()
        )
        normalized["working_time_raw"] = (
            df[resolved.working_time].fillna("").astype(str).str.strip()
        )

        if resolved.end_datetime and resolved.end_datetime in df.columns:
            normalized["end_datetime_raw"] = (
                df[resolved.end_datetime].fillna("").astype(str).str.strip()
            )
        else:
            normalized["end_datetime_raw"] = ""

        if resolved.actual_quality and resolved.actual_quality in df.columns:
            normalized["actual_quality_raw"] = (
                df[resolved.actual_quality].fillna("").astype(str).str.strip()
            )
        else:
            normalized["actual_quality_raw"] = ""

        if resolved.record_type and resolved.record_type in df.columns:
            normalized["record_type_raw"] = (
                df[resolved.record_type].fillna("").astype(str).str.strip()
            )
        else:
            normalized["record_type_raw"] = ""

        normalized["header_row"] = header_row

        normalized["start_datetime"] = parse_datetime_series(
            normalized["start_datetime_raw"],
            tuple(self._config.csv_reader.datetime_formats),
            self._year_min,
            self._year_max,
        )
        normalized["production_date"] = normalized["start_datetime"].dt.date

        return normalized[list(NORMALIZED_COLUMNS)]

    def read_file_with_report(
        self,
        filepath: str | Path,
        *,
        date_filter: date | None = None,
    ) -> tuple[NormalizedSchema, FileIngestionReport]:
        """Parse a single CSV and return normalized rows plus ingestion metadata."""
        path = Path(filepath)
        if not path.is_file():
            raise CsvProcessingError(f"File not found: {path}")

        header_row = self.find_header_row(path)
        header_sample = pd.read_csv(path, skiprows=header_row, nrows=0, low_memory=False)
        resolved = self._resolver.resolve(
            self._resolver.build_norm_map(list(header_sample.columns))
        )

        raw_df = self._read_raw_csv(path, header_row, resolved)
        rows_read = len(raw_df)
        if rows_read == 0:
            machine_name = self._name_resolver.from_filename(path)
            machine_key = self._name_resolver.machine_key(machine_name)
            report = FileIngestionReport(
                source_file=str(path.resolve()),
                header_row=header_row,
                resolved_columns=resolved,
                machine_name=machine_name,
                machine_key=machine_key,
                rows_read=0,
                rows_kept=0,
            )
            return empty_normalized_dataframe(), report

        filtered_df = self._apply_record_type_filter(raw_df, resolved)
        machine_name = self._name_resolver.resolve(filtered_df, resolved, path)
        if not machine_name:
            raise MachineNameMissingError(
                f"Could not determine machine name for {path.name}"
            )
        machine_key = self._name_resolver.machine_key(machine_name)

        normalized = self._build_normalized_frame(
            filtered_df,
            filepath=path,
            resolved=resolved,
            machine_name=machine_name,
            machine_key=machine_key,
            header_row=header_row,
        )

        normalized = normalized.dropna(subset=["production_date"])
        if date_filter is not None:
            normalized = normalized[normalized["production_date"] == date_filter]

        report = FileIngestionReport(
            source_file=str(path.resolve()),
            header_row=header_row,
            resolved_columns=resolved,
            machine_name=machine_name,
            machine_key=machine_key,
            rows_read=rows_read,
            rows_kept=len(normalized),
        )
        return normalized.reset_index(drop=True), report

    def read_file(
        self,
        filepath: str | Path,
        *,
        date_filter: date | None = None,
    ) -> NormalizedSchema:
        """Parse a single CSV into normalized row-level records."""
        dataframe, _report = self.read_file_with_report(
            filepath,
            date_filter=date_filter,
        )
        return dataframe

    def read_files(
        self,
        filepaths: Sequence[str | Path],
        *,
        date_filter: date | None = None,
        log_fn: LogFn | None = None,
    ) -> IngestionResult:
        """
        Parse multiple CSVs and concatenate normalized rows.

        Files that fail validation are recorded in ``skipped_files`` with
        structured per-file reports; processing continues for remaining files.
        """
        frames: list[NormalizedSchema] = []
        processed_files: list[str] = []
        skipped_files: list[str] = []
        reports: list[FileIngestionReport] = []

        total = len(filepaths)
        for idx, filepath in enumerate(filepaths, start=1):
            path = Path(filepath)
            display_name = path.name
            if log_fn:
                log_fn(f"\n[{idx}/{total}] Reading: {display_name}")

            try:
                normalized, report = self.read_file_with_report(
                    path,
                    date_filter=date_filter,
                )
                reports.append(report)
                source = report.source_file

                if report.rows_kept > 0:
                    frames.append(normalized)
                    processed_files.append(source)
                    if log_fn:
                        log_fn(
                            f"  OK  {report.machine_name} "
                            f"[key={report.machine_key}] "
                            f"header_row={report.header_row} "
                            f"rows={report.rows_kept}/{report.rows_read}"
                        )
                else:
                    skipped_files.append(source)
                    if log_fn:
                        log_fn(
                            f"  WARN  No valid rows after filtering "
                            f"(read {report.rows_read}, kept 0)"
                        )
            except CsvProcessingError as exc:
                source = str(path.resolve())
                skipped_files.append(source)
                reports.append(
                    FileIngestionReport(
                        source_file=source,
                        header_row=-1,
                        resolved_columns=ResolvedColumns(
                            start_datetime="",
                            working_time="",
                        ),
                        machine_name="",
                        machine_key="",
                        rows_read=0,
                        rows_kept=0,
                        error=str(exc),
                    )
                )
                if log_fn:
                    log_fn(f"  FAIL  {display_name}: {exc}")
            except Exception as exc:
                source = str(path.resolve())
                skipped_files.append(source)
                reports.append(
                    FileIngestionReport(
                        source_file=source,
                        header_row=-1,
                        resolved_columns=ResolvedColumns(
                            start_datetime="",
                            working_time="",
                        ),
                        machine_name="",
                        machine_key="",
                        rows_read=0,
                        rows_kept=0,
                        error=f"Unexpected error: {exc}",
                    )
                )
                if log_fn:
                    log_fn(f"  FAIL  {display_name}: Unexpected — {exc}")

        if frames:
            combined = pd.concat(frames, ignore_index=True)
        else:
            combined = empty_normalized_dataframe()

        return IngestionResult(
            dataframe=combined,
            processed_files=tuple(processed_files),
            skipped_files=tuple(skipped_files),
            file_reports=tuple(reports),
        )
