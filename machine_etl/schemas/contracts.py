"""Data contracts between ETL pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Final

import pandas as pd

# ---------------------------------------------------------------------------
# Stage 1 — Raw CSV input (on disk)
# ---------------------------------------------------------------------------
# Expected source columns (header names may vary in casing/spacing):
#   StartDateTime, WorkingTime, ActualMachineName | MachineName,
#   RecordType (optional, filter "S"), Actual Quality (optional),
#   EndDateTime (optional)
#
# Physical layout: header may appear within the first N rows (configurable).

RAW_REQUIRED_COLUMNS: Final[frozenset[str]] = frozenset(
    {"startdatetime", "workingtime"}
)
RAW_OPTIONAL_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "enddatetime",
        "actualmachinename",
        "machinename",
        "recordtype",
        "actualquality",
    }
)

# ---------------------------------------------------------------------------
# Stage 2 — Normalized raw dataframe (per file, row-level)
# ---------------------------------------------------------------------------
NORMALIZED_COLUMNS: Final[tuple[str, ...]] = (
    "source_file",
    "machine_name",
    "machine_key",
    "machine_name_raw",
    "start_datetime_raw",
    "end_datetime_raw",
    "working_time_raw",
    "actual_quality_raw",
    "record_type_raw",
    "header_row",
    "start_datetime",
    "production_date",
)

NormalizedSchema = pd.DataFrame
"""
One row per CSV record after header detection, column mapping, and normalization.

Column semantics:
  source_file          : absolute path to originating CSV
  machine_name         : file-level resolved display name
  machine_key          : normalized key (ignores case, spaces, _, -)
  machine_name_raw     : row-level value from ActualMachineName / MachineName
  start_datetime_raw   : original StartDateTime string from CSV
  end_datetime_raw     : original EndDateTime string (empty when absent)
  working_time_raw     : original WorkingTime string (typically HH:MM:SS)
  actual_quality_raw   : original Actual Quality value as string
  record_type_raw      : original RecordType value (empty when absent)
  header_row           : 0-based skiprows index where header was detected
  start_datetime       : parsed StartDateTime for downstream date logic
  production_date      : date derived from start_datetime
"""

# ---------------------------------------------------------------------------
# Stage 3 — Enriched dataframe (row-level, business rules applied)
# ---------------------------------------------------------------------------
ENRICHED_COLUMNS: Final[tuple[str, ...]] = (
    *NORMALIZED_COLUMNS,
    "target_date",
    "end_datetime",
    "working_seconds_raw",
    "overlap_start_datetime",
    "overlap_end_datetime",
    "in_workday_window",
    "normal_working_seconds",
    "actual_quality_bonus_seconds",
    "adjusted_working_seconds",
    "shift_name",
)

EnrichedSchema = pd.DataFrame
"""
Row-level dataframe after working-window clipping and quality bonus.

Additional columns:
  target_date                 : calendar date used for window clipping
  end_datetime                : parsed or derived interval end
  working_seconds_raw         : parsed WorkingTime duration in seconds
  overlap_start_datetime      : clipped interval start (debug)
  overlap_end_datetime        : clipped interval end (debug)
  in_workday_window           : True when normal_working_seconds > 0
  normal_working_seconds      : seconds inside workday window on target_date
  actual_quality_bonus_seconds: per-row quality rule bonus (0 when N/A)
  adjusted_working_seconds    : normal + quality bonus
  shift_name                  : shift assignment from start_datetime vs config shifts
"""

# ---------------------------------------------------------------------------
# Stage 4a — Working-time aggregated output (machine × date grain)
# ---------------------------------------------------------------------------
WORKING_TIME_AGGREGATED_COLUMNS: Final[tuple[str, ...]] = (
    "production_date",
    "machine_name",
    "machine_key",
    "source_files",
    "source_file_count",
    "row_count",
    "valid_record_count",
    "normal_working_seconds",
    "actual_quality_bonus_seconds",
    "actual_quality_row_count",
    "adjusted_working_seconds",
    "working_minutes",
    "working_hhmmss",
    "optimum_runtime_minutes",
    "utilization_pct",
)

# ---------------------------------------------------------------------------
# Stage 4b — Shift-delay aggregated output (machine × date grain)
# ---------------------------------------------------------------------------
# Default config uses shift_1 / shift_2 names plus positional shift1/shift2 aliases.
SHIFT_AGGREGATED_COLUMNS: Final[tuple[str, ...]] = (
    "production_date",
    "machine_name",
    "machine_key",
    "source_files",
    "source_file_count",
    "row_count",
    "valid_record_count",
    "normal_working_seconds",
    "actual_quality_bonus_seconds",
    "actual_quality_row_count",
    "adjusted_working_seconds",
    "working_minutes",
    "working_hhmmss",
    "optimum_runtime_minutes",
    "utilization_pct",
    "shift_1_first_start",
    "shift_1_delay_minutes",
    "shift_2_first_start",
    "shift_2_delay_minutes",
    "shift1_first_start",
    "shift1_delay_minutes",
    "shift2_first_start",
    "shift2_delay_minutes",
    "machine_loss_minutes",
)

# ---------------------------------------------------------------------------
# Stage 4 — Full aggregated output (machine × date grain, incl. shift metrics)
# ---------------------------------------------------------------------------
AGGREGATED_COLUMNS: Final[tuple[str, ...]] = SHIFT_AGGREGATED_COLUMNS

AggregatedSchema = pd.DataFrame
"""
One row per (machine_name, production_date).

Working-time fields are populated by ``WorkingTimeAggregator``.
Shift-delay fields are populated by ``ShiftAggregator`` and merged by
``MachineDateAggregator``.
"""

# ---------------------------------------------------------------------------
# Stage 5 — Power BI export (flat, dashboard-ready)
# ---------------------------------------------------------------------------
POWERBI_COLUMNS: Final[tuple[str, ...]] = (
    "MachineName",
    "MachineKey",
    "Date",
    "Year",
    "Month",
    "MonthName",
    "Day",
    "ISOWeek",
    "NormalWorkingSeconds",
    "ActualQualityExtraSeconds",
    "AdjustedWorkingSeconds",
    "AdjustedWorkingHHMMSS",
    "AdjustedMinutes",
    "AdjustedUtilizationPercent",
    "OptimumMinutes",
    "MorningShiftFirstStart",
    "MorningShiftDelayMinutes",
    "EveningShiftFirstStart",
    "EveningShiftDelayMinutes",
    "MachineLossMinutes",
    "SourceFileCount",
    "RecordCount",
    "ValidRecordCount",
    "ActualQualityRowCount",
    "SourceFiles",
)

PowerBISchema = pd.DataFrame
"""
Star-schema-friendly flat table for Power BI import.

Date columns are explicit to simplify time-intelligence DAX.
MachineName is the single dimension key for machine-level visuals.
"""

# ---------------------------------------------------------------------------
# Stage 6 — Power BI support tables (dimensions + refresh metadata)
# ---------------------------------------------------------------------------
# These are pure reshapes of POWERBI_COLUMNS data - no new business logic.
# They exist so Power BI gets a small star schema (fact + dims) instead of
# one wide flat table, without moving any calculation out of Python.

DATE_DIMENSION_COLUMNS: Final[tuple[str, ...]] = (
    "DateKey",
    "Date",
    "Year",
    "Month",
    "MonthName",
    "Day",
    "ISOWeek",
    "Quarter",
)

DateDimensionSchema = pd.DataFrame
"""One row per distinct Date present in the Power BI fact table."""

MACHINE_DIMENSION_COLUMNS: Final[tuple[str, ...]] = (
    "MachineKey",
    "MachineNameDisplay",
)

MachineDimensionSchema = pd.DataFrame
"""One row per distinct MachineKey present in the Power BI fact table."""

REFRESH_METADATA_COLUMNS: Final[tuple[str, ...]] = (
    "RefreshTimestamp",
    "CSVFileCount",
    "MachineCount",
    "FactRowCount",
)

RefreshMetadataSchema = pd.DataFrame
"""Single-row table describing the most recent export refresh."""


@dataclass(frozen=True)
class PipelineResult:
    """Container returned by ETLPipeline.run()."""

    normalized: NormalizedSchema
    enriched: EnrichedSchema
    aggregated: AggregatedSchema
    powerbi: PowerBISchema
    processed_files: tuple[str, ...]
    skipped_files: tuple[str, ...]
    selected_date: date | None
    warnings: tuple[str, ...] = ()
    # One machine_etl.io.metadata.FileIngestionReport per input file.
    file_reports: tuple[Any, ...] = ()