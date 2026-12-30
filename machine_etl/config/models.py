"""Central configuration models for the machine ETL pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Sequence
import sys

# Detect the application root directory

if getattr(sys, "frozen", False):
    # Running as packaged EXE
    APP_DIR = Path(sys.executable).parent
else:
    # Running from source code
    APP_DIR = Path(__file__).resolve().parents[2]

@dataclass(frozen=True)
class TimeWindowConfig:
    """Inclusive working-time window applied to row timestamps."""

    start: time
    end: time


@dataclass(frozen=True)
class ShiftConfig:
    """Single production shift used for delay / machine-loss analysis."""

    name: str
    label: str
    start: time
    end: time


@dataclass(frozen=True)
class ShiftAnalysisConfig:
    """
    Rules for shift delay calculation when activity is missing.

    When a machine has no ``StartDateTime`` records inside a shift window:
      - ``{shift}_first_start`` is null
      - ``{shift}_delay_minutes`` = ``missing_shift_delay_minutes`` (default 0.0)

    ``machine_loss_minutes`` is the sum of per-shift delay minutes.
    """

    missing_shift_delay_minutes: float = 0.0


@dataclass(frozen=True)
class WorkingTimeConfig:
    """Global working-time and utilization parameters."""

    optimum_runtime_minutes: float = 900.0
    actual_quality_seconds_per_count: float = 30.0


@dataclass(frozen=True)
class MachineRuleConfig:
    """
    Per-machine or pattern-based business rules.

    ``machine_patterns`` supports fnmatch-style wildcards against ``machine_key``
    (e.g. ``"laminator*"``, ``"press1"``).

    When ``use_actual_quality_bonus`` is True, rows where ``actual_quality_value``
    matches contribute ``multiplier_seconds`` each (falls back to
    ``WorkingTimeConfig.actual_quality_seconds_per_count`` when None).
    """

    name: str
    machine_patterns: Sequence[str]
    use_actual_quality_bonus: bool = False
    actual_quality_value: int = 1
    multiplier_seconds: float | None = None


@dataclass(frozen=True)
class MachineNameConfig:
    """Machine-name resolution and normalization behavior."""

    prefer_columns: Sequence[str] = ("actualmachinename", "machinename")
    strip_filename_suffix_pattern: str = r"_\d{6,8}.*|_Processing.*"
    normalize_whitespace: bool = True


@dataclass(frozen=True)
class ColumnMappingConfig:
    """
    Canonical column names after normalization.

    Keys are normalized identifiers (lowercase, no spaces/dashes).
    Values are the preferred source header names when multiple aliases exist.
    """

    start_datetime: str = "StartDateTime"
    end_datetime: str = "EndDateTime"
    working_time: str = "WorkingTime"
    actual_machine_name: str = "ActualMachineName"
    machine_name: str = "MachineName"
    record_type: str = "RecordType"
    actual_quality: str = "Actual Quality"


@dataclass(frozen=True)
class CsvReaderConfig:
    """CSV ingestion settings."""

    header_scan_rows: int = 5
    record_type_filter: str = "S"
    datetime_formats: Sequence[str] = (
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
    )
    valid_year_min_offset: int = 6
    valid_year_max_offset: int = 2


@dataclass(frozen=True)
class OutputConfig:
    """Output file naming and destination settings."""

    powerbi_filename_template: str = "machine_production_{timestamp}.csv"
    powerbi_excel_filename_template: str = "machine_production_{timestamp}.xlsx"
    powerbi_parquet_filename_template: str = "machine_production_{timestamp}.parquet"
    timestamp_format: str = "%Y%m%d_%H%M%S"
    # Base folder used when a run does not specify an output folder.
    default_output_dir: Path = APP_DIR / "output"
    excel_copy_to_downloads: bool = True

    # Fixed (non-timestamped) filenames for the accumulating historical
    # Power BI fact table. Unlike the templates above, these are stable
    # across runs so Power BI can point at one growing dataset.
    powerbi_history_filename: str = "machine_production_history.csv"
    powerbi_history_excel_filename: str = "machine_production_history.xlsx"
    powerbi_history_parquet_filename: str = "machine_production_history.parquet"


    # Fixed fact-table output owned by ExportManager (machine_etl.export.
    # export_manager). Deliberately separate from the history settings above:
    # this is the single, stable location Power BI's data source should point
    # at and refresh against. `fact_table_dir` is relative to the pipeline's
    # output_dir unless it is an absolute path.
    fact_table_dir: Path = Path("data_output")
    fact_table_csv_filename: str = "machine_fact_table.csv"
    fact_table_excel_filename: str = "machine_fact_table.xlsx"

    # Power BI support tables (date dimension, machine dimension, refresh
    # metadata), written alongside the fact table in the same fact_table_dir.
    # These are pure reshapes of the fact table - no separate business logic.
    dim_date_csv_filename: str = "dim_date.csv"
    dim_date_excel_filename: str = "dim_date.xlsx"
    dim_machine_csv_filename: str = "dim_machine.csv"
    dim_machine_excel_filename: str = "dim_machine.xlsx"
    refresh_metadata_csv_filename: str = "refresh_metadata.csv"
    refresh_metadata_excel_filename: str = "refresh_metadata.xlsx"
    

@dataclass(frozen=True)
class AppConfig:
    """Root configuration object passed through the ETL pipeline."""

    workday_window: TimeWindowConfig
    shifts: Sequence[ShiftConfig]
    working_time: WorkingTimeConfig
    machine_rules: Sequence[MachineRuleConfig]
    machine_names: MachineNameConfig = field(default_factory=MachineNameConfig)
    csv_reader: CsvReaderConfig = field(default_factory=CsvReaderConfig)
    columns: ColumnMappingConfig = field(default_factory=ColumnMappingConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    shift_analysis: ShiftAnalysisConfig = field(default_factory=ShiftAnalysisConfig)

    def get_shift(self, name: str) -> ShiftConfig:
        """Return a shift by internal name; raises KeyError if not found."""
        for shift in self.shifts:
            if shift.name == name:
                return shift
        raise KeyError(f"Unknown shift: {name!r}")

