"""Power BI-ready dataset export."""

from __future__ import annotations

import calendar
from datetime import datetime
from pathlib import Path

import pandas as pd

from machine_etl.config.models import AppConfig, OutputConfig
from machine_etl.schemas.contracts import (
    DATE_DIMENSION_COLUMNS,
    MACHINE_DIMENSION_COLUMNS,
    POWERBI_COLUMNS,
    REFRESH_METADATA_COLUMNS,
    AggregatedSchema,
    DateDimensionSchema,
    MachineDimensionSchema,
    PowerBISchema,
    RefreshMetadataSchema,
    
)


class PowerBIExporter:
    """
    Transform aggregated data into a flat Power BI import table and write to disk.

    Supports CSV and Excel export formats, plus a historical fact-table
    workflow (see ``export_historical``) that upserts rows into a single
    accumulating dataset keyed on machine + date.

    ``to_powerbi_schema`` and ``merge_into_history`` are the two building
    blocks reused by ``machine_etl.export.export_manager.ExportManager`` to
    write the fixed-path fact table Power BI refreshes against, so schema
    mapping and upsert rules never live in more than one place.

    ``build_date_dimension``, ``build_machine_dimension``, and
    ``build_refresh_metadata`` derive Power BI support tables purely by
    reshaping an already-built fact table - no additional business logic.
    """

    #: Columns that uniquely identify one historical fact-table row.
    #: Used to upsert new runs into the accumulating dataset.
    HISTORY_KEY_COLUMNS: tuple[str, ...] = ("MachineKey", "Date")

    def __init__(self, config: OutputConfig) -> None:
        self._config = config

    @classmethod
    def from_config(cls, config: AppConfig) -> PowerBIExporter:
        """Factory from root application config."""
        return cls(config.output)

    def to_powerbi_schema(self, aggregated: AggregatedSchema) -> PowerBISchema:
        """
        Map aggregated columns to Power BI-friendly names and add calendar columns.

        Output conforms to POWERBI_COLUMNS in schemas.contracts.
        """
        if aggregated.empty:
            return pd.DataFrame(columns=list(POWERBI_COLUMNS))

        dates = pd.to_datetime(aggregated["production_date"])
        morning_start = self._pick_shift_column(aggregated, 1, "first_start")
        morning_delay = self._pick_shift_column(aggregated, 1, "delay_minutes")
        evening_start = self._pick_shift_column(aggregated, 2, "first_start")
        evening_delay = self._pick_shift_column(aggregated, 2, "delay_minutes")

        powerbi = pd.DataFrame(
            {
                "MachineName": aggregated["machine_name"].astype(str),
                "MachineKey": aggregated["machine_key"].astype(str),
                "Date": dates.dt.date,
                "Year": dates.dt.year.astype("int64"),
                "Month": dates.dt.month.astype("int64"),
                "MonthName": dates.dt.month.map(lambda m: calendar.month_abbr[m]),
                "Day": dates.dt.day.astype("int64"),
                "ISOWeek": dates.dt.isocalendar().week.astype("int64"),
                "NormalWorkingSeconds": aggregated["normal_working_seconds"].round(2),
                "ActualQualityExtraSeconds": aggregated[
                    "actual_quality_bonus_seconds"
                ].round(2),
                "AdjustedWorkingSeconds": aggregated["adjusted_working_seconds"].round(2),
                "AdjustedWorkingHHMMSS": aggregated["working_hhmmss"].astype(str),
                "AdjustedMinutes": aggregated["working_minutes"].round(2),
                "AdjustedUtilizationPercent": aggregated["utilization_pct"].round(1),
                "OptimumMinutes": aggregated["optimum_runtime_minutes"].round(2),
                "MorningShiftFirstStart": morning_start,
                "MorningShiftDelayMinutes": morning_delay.round(2),
                "EveningShiftFirstStart": evening_start,
                "EveningShiftDelayMinutes": evening_delay.round(2),
                "MachineLossMinutes": aggregated["machine_loss_minutes"].round(2),
                "SourceFileCount": aggregated["source_file_count"].astype("int64"),
                "RecordCount": aggregated["row_count"].astype("int64"),
                "ValidRecordCount": aggregated["valid_record_count"].astype("int64"),
                "ActualQualityRowCount": aggregated["actual_quality_row_count"].astype(
                    "int64"
                ),
                "SourceFiles": aggregated["source_files"].map(self._file_names_only),
            }
        )
        return powerbi[list(POWERBI_COLUMNS)]

    @staticmethod
    def _file_names_only(source_files: object) -> str:
        """Drop folders from pipe-delimited paths so exports hold no local paths."""
        parts = str(source_files).split("|")
        return "|".join(part.replace("\\", "/").rsplit("/", 1)[-1] for part in parts)

    @staticmethod
    def _pick_shift_column(
        aggregated: pd.DataFrame,
        shift_index: int,
        suffix: str,
    ) -> pd.Series:
        """Prefer config-style shift_N columns, then positional shiftN aliases."""
        preferred = f"shift_{shift_index}_{suffix}"
        fallback = f"shift{shift_index}_{suffix}"
        if preferred in aggregated.columns:
            return aggregated[preferred]
        if fallback in aggregated.columns:
            return aggregated[fallback]
        return pd.Series(pd.NaT if suffix == "first_start" else 0.0, index=aggregated.index)

    # ------------------------------------------------------------------
    # Power BI support tables (dimensions + refresh metadata)
    # ------------------------------------------------------------------
    # These reshape an already-built Power BI fact table (from
    # to_powerbi_schema / merge_into_history) into a small star schema.
    # No new business logic is introduced here - only reuse and reshaping
    # of columns the fact table already carries.

    def build_date_dimension(self, powerbi: PowerBISchema) -> DateDimensionSchema:
        """
        Build a date dimension from the distinct dates already in ``powerbi``.

        Reuses the Year/Month/MonthName/Day/ISOWeek columns the fact table
        already computed (see ``to_powerbi_schema``) instead of recomputing
        calendar fields separately, so fact and dimension can never drift
        out of sync. Adds ``Quarter`` and ``DateKey`` (an integer YYYYMMDD
        surrogate key) - the two fields not already present. ``DateKey``
        gives Power BI an unambiguous integer join key that doesn't depend
        on how the CSV connector infers the ``Date`` column's date format.
        """
        if powerbi.empty:
            return pd.DataFrame(columns=list(DATE_DIMENSION_COLUMNS))

        dim = (
            powerbi[["Date", "Year", "Month", "MonthName", "Day", "ISOWeek"]]
            .drop_duplicates(subset=["Date"])
            .copy()
        )
        parsed = pd.to_datetime(dim["Date"])
        dim["Quarter"] = parsed.dt.quarter.astype("int64")
        dim["DateKey"] = parsed.dt.strftime("%Y%m%d").astype("int64")
        dim = dim.sort_values("Date").reset_index(drop=True)
        return dim[list(DATE_DIMENSION_COLUMNS)]

    def build_machine_dimension(self, powerbi: PowerBISchema) -> MachineDimensionSchema:
        """Build a machine dimension from the distinct machines already in ``powerbi``."""
        if powerbi.empty:
            return pd.DataFrame(columns=list(MACHINE_DIMENSION_COLUMNS))

        dim = (
            powerbi[["MachineKey", "MachineName"]]
            .drop_duplicates(subset=["MachineKey"])
            .rename(columns={"MachineName": "MachineNameDisplay"})
            .sort_values("MachineKey")
            .reset_index(drop=True)
        )
        return dim[list(MACHINE_DIMENSION_COLUMNS)]

    def build_refresh_metadata(
        self,
        powerbi: PowerBISchema,
        *,
        csv_file_count: int | None = None,
    ) -> RefreshMetadataSchema:
        """
        Build a single-row refresh metadata table describing ``powerbi``.

        Args:
            csv_file_count: Authoritative count of distinct CSV files processed
                in this ETL run (e.g. ``len(PipelineResult.processed_files)``).
                When omitted, falls back to the number of distinct filenames
                recorded across the fact table's pipe-delimited ``SourceFiles``
                column - i.e. every file that has ever contributed to it.
        """
        if csv_file_count is None:
            seen_files: set[str] = set()
            if not powerbi.empty:
                for entry in powerbi["SourceFiles"].astype(str):
                    seen_files.update(part for part in entry.split("|") if part)
            csv_file_count = len(seen_files)

        machine_count = int(powerbi["MachineKey"].nunique()) if not powerbi.empty else 0

        return pd.DataFrame(
            [
                {
                    "RefreshTimestamp": pd.Timestamp.now(),
                    "CSVFileCount": int(csv_file_count),
                    "MachineCount": machine_count,
                    "FactRowCount": int(len(powerbi)),
                }
            ]
        )[list(REFRESH_METADATA_COLUMNS)]

    def resolve_output_path(
        self,
        *,
        output_dir: Path | None = None,
        extension: str = "csv",
    ) -> Path:
        """Build timestamped output path from configured filename template."""
        timestamp = datetime.now().strftime(self._config.timestamp_format)
        if extension.lower() == "csv":
            template = self._config.powerbi_filename_template
        elif extension.lower() in {"xlsx", "xls"}:
            template = self._config.powerbi_excel_filename_template
        else:
            template = self._config.powerbi_parquet_filename_template

        filename = template.format(timestamp=timestamp)
        directory = output_dir or self._config.default_output_dir or Path.cwd()
        directory.mkdir(parents=True, exist_ok=True)
        return directory / filename

    def write_csv(
        self,
        powerbi: PowerBISchema,
        output_path: Path | None = None,
    ) -> Path:
        """Write UTF-8 CSV with BOM for Excel compatibility."""
        path = output_path or self.resolve_output_path(extension="csv")
        powerbi.to_csv(path, index=False, encoding="utf-8-sig")
        return path

    def write_excel(
        self,
        powerbi: PowerBISchema,
        output_path: Path | None = None,
        *,
        sheet_name: str = "MachineProduction",
    ) -> Path:
        """Write Excel workbook with a single import sheet (any DataFrame, not just the fact table)."""
        path = output_path or self.resolve_output_path(extension="xlsx")
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            powerbi.to_excel(writer, sheet_name=sheet_name, index=False)
        return path

    def write_parquet(
        self,
        powerbi: PowerBISchema,
        output_path: Path | None = None,
    ) -> Path:
        """Write Parquet for larger datasets (optional dependency)."""
        path = output_path or self.resolve_output_path(extension="parquet")
        powerbi.to_parquet(path, index=False)
        return path

    def export(
        self,
        aggregated: AggregatedSchema,
        *,
        output_dir: Path | None = None,
        write_csv: bool = True,
        write_excel: bool = False,
        write_parquet: bool = False,
    ) -> dict[str, Path]:
        """Convert aggregated data and write requested export formats."""
        powerbi = self.to_powerbi_schema(aggregated)
        outputs: dict[str, Path] = {}
        if write_csv:
            outputs["csv"] = self.write_csv(
                powerbi,
                self.resolve_output_path(output_dir=output_dir, extension="csv"),
            )
        if write_excel:
            outputs["excel"] = self.write_excel(
                powerbi,
                self.resolve_output_path(output_dir=output_dir, extension="xlsx"),
            )
        if write_parquet:
            outputs["parquet"] = self.write_parquet(
                powerbi,
                self.resolve_output_path(output_dir=output_dir, extension="parquet"),
            )
        return outputs

    # ------------------------------------------------------------------
    # Historical fact-table workflow
    # ------------------------------------------------------------------
    # The methods above always write a fresh, timestamped snapshot file.
    # The methods below instead upsert new machine-date rows into a single,
    # fixed-name file that accumulates history across many ETL runs — the
    # dataset Power BI should point at for trend/time-intelligence reporting.

    def resolve_history_path(
        self,
        *,
        output_dir: Path | None = None,
        extension: str = "csv",
    ) -> Path:
        """Build the fixed (non-timestamped) path for the historical fact table."""
        if extension.lower() == "csv":
            filename = self._config.powerbi_history_filename
        elif extension.lower() in {"xlsx", "xls"}:
            filename = self._config.powerbi_history_excel_filename
        else:
            filename = self._config.powerbi_history_parquet_filename

        directory = output_dir or self._config.default_output_dir

        directory.mkdir(parents=True, exist_ok=True)
        return directory / filename

    def _read_existing_history(self, path: Path, extension: str) -> pd.DataFrame:
        """Load a previously written historical fact table, if one exists."""
        if not path.exists():
            return pd.DataFrame(columns=list(POWERBI_COLUMNS))

        if extension.lower() == "csv":
            existing = pd.read_csv(path, encoding="utf-8-sig")
        elif extension.lower() in {"xlsx", "xls"}:
            existing = pd.read_excel(path, sheet_name="MachineProduction")
        else:
            existing = pd.read_parquet(path)

        if "Date" in existing.columns:
            existing["Date"] = pd.to_datetime(existing["Date"]).dt.date

        # Tolerate older history files written before a schema change by
        # backfilling any newly-added Power BI columns.
        for column in POWERBI_COLUMNS:
            if column not in existing.columns:
                existing[column] = pd.NA
        return existing[list(POWERBI_COLUMNS)]
        # ------------------------------------------------------------------
    # Power BI datatype coercion
    # ------------------------------------------------------------------

    _POWERBI_INT_COLUMNS: tuple[str, ...] = (
        "Year",
        "Month",
        "Day",
        "ISOWeek",
        "SourceFileCount",
        "RecordCount",
        "ValidRecordCount",
        "ActualQualityRowCount",
    )

    _POWERBI_FLOAT_COLUMNS: tuple[str, ...] = (
        "NormalWorkingSeconds",
        "ActualQualityExtraSeconds",
        "AdjustedWorkingSeconds",
        "AdjustedMinutes",
        "AdjustedUtilizationPercent",
        "OptimumMinutes",
        "MorningShiftDelayMinutes",
        "EveningShiftDelayMinutes",
        "MachineLossMinutes",
    )

    def _coerce_powerbi_dtypes(
        self,
        df: pd.DataFrame,
    ) -> pd.DataFrame:
        """
        Force Power BI columns to stable datatypes before export.
        """

        df = df.copy()

        for column in self._POWERBI_INT_COLUMNS:
            if column in df.columns:
                df[column] = (
                    pd.to_numeric(df[column], errors="coerce")
                    .astype("Int64")
                )

        for column in self._POWERBI_FLOAT_COLUMNS:
            if column in df.columns:
                df[column] = (
                    pd.to_numeric(df[column], errors="coerce")
                    .astype("float64")
                )

        return df

    def merge_into_history(
        self,
        new_rows: PowerBISchema,
        path: Path,
        extension: str = "csv",
    ) -> pd.DataFrame:
        """
        Merge new ETL rows into the historical fact table.
        """

        existing = self._read_existing_history(path, extension)

        combined = pd.concat(
            [existing, new_rows],
            ignore_index=True,
        )

        combined = combined.drop_duplicates(
            subset=list(self.HISTORY_KEY_COLUMNS),
            keep="last",
        )

        combined = combined.sort_values(
            ["Date", "MachineName"]
        ).reset_index(drop=True)

        combined = self._coerce_powerbi_dtypes(combined)

        return combined[list(POWERBI_COLUMNS)]

    def export_historical(
        self,
        aggregated: AggregatedSchema,
        *,
        output_dir: Path | None = None,
        write_csv: bool = True,
        write_excel: bool = False,
        write_parquet: bool = False,
    ) -> dict[str, Path]:
        """
        Convert aggregated data and upsert it into the historical fact table(s).

        ``aggregated`` may contain one date or many (e.g. when
        ``selected_date`` was left as ``None`` upstream so the pipeline
        processed full historical CSV exports). Each machine-date row is
        merged into the accumulating file(s) at the fixed history path(s),
        so repeated runs — daily or backfilled — build up one continuous
        dataset for Power BI rather than one file per run.
        """
        new_rows = self.to_powerbi_schema(aggregated)
        outputs: dict[str, Path] = {}
        if new_rows.empty:
            return outputs

        if write_csv:
            path = self.resolve_history_path(output_dir=output_dir, extension="csv")
            merged = self.merge_into_history(new_rows, path, "csv")
            merged.to_csv(path, index=False, encoding="utf-8-sig")
            outputs["csv"] = path

        if write_excel:
            path = self.resolve_history_path(output_dir=output_dir, extension="xlsx")
            merged = self.merge_into_history(new_rows, path, "xlsx")
            with pd.ExcelWriter(path, engine="openpyxl") as writer:
                merged.to_excel(writer, sheet_name="MachineProduction", index=False)
            outputs["excel"] = path

        if write_parquet:
            path = self.resolve_history_path(output_dir=output_dir, extension="parquet")
            merged = self.merge_into_history(new_rows, path, "parquet")
            merged.to_parquet(path, index=False)
            outputs["parquet"] = path

        return outputs
    