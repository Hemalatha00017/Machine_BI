"""
Fixed-path export orchestration for Power BI-facing outputs.

This module is deliberately thin. All ETL/business logic (ingestion,
enrichment, aggregation) and all schema/upsert logic (column mapping,
machine+date merge rules) already live elsewhere - see
``machine_etl.aggregate`` and ``machine_etl.export.powerbi.PowerBIExporter``.

``ExportManager`` owns exactly one concern: guaranteeing that Power BI always
finds its fact table and support tables at the same, stable file paths,
safely overwritten in place on every run. It does not recompute or reshape
data itself beyond calling into ``PowerBIExporter`` for schema mapping,
upsert rules, and support-table construction - it only decides *where*
results land on disk.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from machine_etl.config.models import AppConfig, OutputConfig
from machine_etl.export.powerbi import PowerBIExporter
from machine_etl.schemas.contracts import AggregatedSchema


@dataclass
class FactTableExportResult:
    """Fixed-path file(s) written by one ``ExportManager.export_fact_table`` call."""

    csv_path: Path | None = None
    excel_path: Path | None = None

    @property
    def paths(self) -> dict[str, Path]:
        """Non-null paths keyed by format, e.g. ``{"csv": ..., "excel": ...}``."""
        paths: dict[str, Path] = {}
        if self.csv_path is not None:
            paths["csv"] = self.csv_path
        if self.excel_path is not None:
            paths["excel"] = self.excel_path
        return paths


@dataclass
class SupportTableExportResult:
    """Fixed-path support-table file(s) written by ``ExportManager.export_support_tables``."""

    date_dimension_csv: Path | None = None
    date_dimension_excel: Path | None = None
    machine_dimension_csv: Path | None = None
    machine_dimension_excel: Path | None = None
    refresh_metadata_csv: Path | None = None
    refresh_metadata_excel: Path | None = None

    @property
    def paths(self) -> dict[str, Path]:
        """Non-null paths keyed by field name, e.g. ``{"date_dimension_csv": ...}``."""
        fields = (
            "date_dimension_csv",
            "date_dimension_excel",
            "machine_dimension_csv",
            "machine_dimension_excel",
            "refresh_metadata_csv",
            "refresh_metadata_excel",
        )
        return {name: getattr(self, name) for name in fields if getattr(self, name) is not None}


@dataclass
class ExportManagerResult:
    """Bundled result of ``ExportManager.export_all``: fact table + support tables."""

    fact_table: FactTableExportResult
    support_tables: SupportTableExportResult


class ExportManager:
    """
    Write the stable Power BI file(s) that reports refresh against: the fact
    table plus a small set of support tables (date dimension, machine
    dimension, refresh metadata).

    By default this produces, all under ``data_output/``:
      - ``machine_fact_table.csv`` / ``.xlsx``      (see ``export_fact_table``)
      - ``dim_date.csv`` / ``.xlsx``                 (see ``export_support_tables``)
      - ``dim_machine.csv`` / ``.xlsx``
      - ``refresh_metadata.csv`` / ``.xlsx``

    (directory and filenames configurable via ``OutputConfig.fact_table_*``
    and ``OutputConfig.dim_*`` / ``OutputConfig.refresh_metadata_*``).

    Every call upserts the newly aggregated machine-date rows into whatever
    is already at the fact-table path and overwrites all files in place, so
    the fact table grows over time while Power BI's data source paths never
    change. The support tables are pure reshapes of the fact table (no
    additional business logic) and are always rebuilt in full from its
    current contents, since a dimension table should always reflect the
    complete, current set of dates/machines rather than being upserted
    incrementally.
    """

    def __init__(
        self,
        config: OutputConfig,
        powerbi_exporter: PowerBIExporter,
    ) -> None:
        self._config = config
        self._exporter = powerbi_exporter

    @classmethod
    def from_config(
        cls,
        config: AppConfig,
        *,
        powerbi_exporter: PowerBIExporter | None = None,
    ) -> "ExportManager":
        """
        Factory from root application config.

        Reuses (or builds) a ``PowerBIExporter`` rather than duplicating its
        schema-mapping / upsert logic.
        """
        return cls(
            config.output,
            powerbi_exporter or PowerBIExporter.from_config(config),
        )

    def _resolve_dir(self, output_dir: Path | None) -> Path:
        """
        Resolve the fixed fact-table directory.

        ``OutputConfig.fact_table_dir`` is treated as relative to
        ``output_dir`` (the pipeline's run output folder) when it isn't
        already absolute, so a single run can still route CSV/Excel/Parquet
        snapshots and the fact table under one shared output root.
        """
        fact_dir = self._config.fact_table_dir or Path("data_output")
        if fact_dir.is_absolute():
            directory = fact_dir
        else:
            base = output_dir or self._config.default_output_dir or Path.cwd()
            directory = base / fact_dir
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def fact_table_csv_path(self, *, output_dir: Path | None = None) -> Path:
        """Fixed CSV path Power BI should point at (identical on every run)."""
        return self._resolve_dir(output_dir) / self._config.fact_table_csv_filename

    def fact_table_excel_path(self, *, output_dir: Path | None = None) -> Path:
        """Fixed Excel path Power BI should point at (identical on every run)."""
        return self._resolve_dir(output_dir) / self._config.fact_table_excel_filename

    def date_dimension_csv_path(self, *, output_dir: Path | None = None) -> Path:
        """Fixed CSV path for the date dimension support table."""
        return self._resolve_dir(output_dir) / self._config.dim_date_csv_filename

    def date_dimension_excel_path(self, *, output_dir: Path | None = None) -> Path:
        """Fixed Excel path for the date dimension support table."""
        return self._resolve_dir(output_dir) / self._config.dim_date_excel_filename

    def machine_dimension_csv_path(self, *, output_dir: Path | None = None) -> Path:
        """Fixed CSV path for the machine dimension support table."""
        return self._resolve_dir(output_dir) / self._config.dim_machine_csv_filename

    def machine_dimension_excel_path(self, *, output_dir: Path | None = None) -> Path:
        """Fixed Excel path for the machine dimension support table."""
        return self._resolve_dir(output_dir) / self._config.dim_machine_excel_filename

    def refresh_metadata_csv_path(self, *, output_dir: Path | None = None) -> Path:
        """Fixed CSV path for the refresh metadata support table."""
        return self._resolve_dir(output_dir) / self._config.refresh_metadata_csv_filename

    def refresh_metadata_excel_path(self, *, output_dir: Path | None = None) -> Path:
        """Fixed Excel path for the refresh metadata support table."""
        return self._resolve_dir(output_dir) / self._config.refresh_metadata_excel_filename

    def export_fact_table(
        self,
        aggregated: AggregatedSchema,
        *,
        output_dir: Path | None = None,
        write_csv: bool = True,
        write_excel: bool = True,
    ) -> FactTableExportResult:
        """
        Upsert ``aggregated`` into the fixed fact-table file(s) and overwrite in place.

        Column mapping comes from ``PowerBIExporter.to_powerbi_schema`` and the
        (MachineKey, Date) upsert comes from ``PowerBIExporter.merge_into_history`` -
        both reused as-is so the fact table's schema and merge behavior stay
        identical to the rest of the Power BI export workflow. ``aggregated``
        may span one date or many; either way, existing rows for machine-dates
        not present in this run are preserved.
        """
        result = FactTableExportResult()
        new_rows = self._exporter.to_powerbi_schema(aggregated)
        if new_rows.empty:
            return result

        if write_csv:
            path = self.fact_table_csv_path(output_dir=output_dir)
            merged = self._exporter.merge_into_history(new_rows, path, "csv")
            merged.to_csv(path, index=False, encoding="utf-8-sig")
            result.csv_path = path

        if write_excel:
            path = self.fact_table_excel_path(output_dir=output_dir)
            merged = self._exporter.merge_into_history(new_rows, path, "xlsx")
            with pd.ExcelWriter(path, engine="openpyxl") as writer:
                merged.to_excel(writer, sheet_name="MachineProduction", index=False)
            result.excel_path = path

        return result

    def export_support_tables(
        self,
        aggregated: AggregatedSchema,
        *,
        output_dir: Path | None = None,
        write_csv: bool = True,
        write_excel: bool = True,
        csv_file_count: int | None = None,
    ) -> SupportTableExportResult:
        """
        (Re)build and overwrite the Power BI support tables: date dimension,
        machine dimension, and refresh metadata.

        Unlike ``export_fact_table``, these are not incrementally upserted -
        each call rebuilds them in full from the fact table's current
        contents (fresh rows merged against whatever is already on disk),
        since a dimension table should always reflect the complete, current
        set of dates/machines rather than accumulate stale entries.

        Args:
            csv_file_count: Authoritative count of distinct CSV files
                processed in this ETL run (e.g.
                ``len(PipelineResult.processed_files)``) to record in the
                refresh metadata table. Falls back to
                ``PowerBIExporter.build_refresh_metadata``'s default (distinct
                filenames recorded across the fact table) when omitted.
        """
        result = SupportTableExportResult()
        new_rows = self._exporter.to_powerbi_schema(aggregated)
        if new_rows.empty:
            return result

        # Merge against the current on-disk fact table so the dimensions and
        # metadata reflect the same complete, up-to-date dataset that
        # export_fact_table just wrote (or is about to write) - this reuses
        # the identical upsert rules rather than reimplementing them.
        fact_csv_path = self.fact_table_csv_path(output_dir=output_dir)
        merged = self._exporter.merge_into_history(new_rows, fact_csv_path, "csv")

        date_dim = self._exporter.build_date_dimension(merged)
        machine_dim = self._exporter.build_machine_dimension(merged)
        refresh_metadata = self._exporter.build_refresh_metadata(
            merged, csv_file_count=csv_file_count
        )

        if write_csv:
            path = self.date_dimension_csv_path(output_dir=output_dir)
            self._exporter.write_csv(date_dim, path)
            result.date_dimension_csv = path

            path = self.machine_dimension_csv_path(output_dir=output_dir)
            self._exporter.write_csv(machine_dim, path)
            result.machine_dimension_csv = path

            path = self.refresh_metadata_csv_path(output_dir=output_dir)
            self._exporter.write_csv(refresh_metadata, path)
            result.refresh_metadata_csv = path

        if write_excel:
            path = self.date_dimension_excel_path(output_dir=output_dir)
            self._exporter.write_excel(date_dim, path, sheet_name="DimDate")
            result.date_dimension_excel = path

            path = self.machine_dimension_excel_path(output_dir=output_dir)
            self._exporter.write_excel(machine_dim, path, sheet_name="DimMachine")
            result.machine_dimension_excel = path

            path = self.refresh_metadata_excel_path(output_dir=output_dir)
            self._exporter.write_excel(refresh_metadata, path, sheet_name="RefreshMetadata")
            result.refresh_metadata_excel = path

        return result

    def export_all(
        self,
        aggregated: AggregatedSchema,
        *,
        output_dir: Path | None = None,
        write_csv: bool = True,
        write_excel: bool = True,
        write_support_tables: bool = True,
        csv_file_count: int | None = None,
    ) -> ExportManagerResult:
        """
        Write the fact table and (by default) the Power BI support tables
        from one aggregation result. This is the single entry point ETL
        callers should use; ``export_fact_table`` / ``export_support_tables``
        remain available individually for callers that only need one.
        """
        fact_table = self.export_fact_table(
            aggregated,
            output_dir=output_dir,
            write_csv=write_csv,
            write_excel=write_excel,
        )
        support_tables = SupportTableExportResult()
        if write_support_tables:
            support_tables = self.export_support_tables(
                aggregated,
                output_dir=output_dir,
                write_csv=write_csv,
                write_excel=write_excel,
                csv_file_count=csv_file_count,
            )
        return ExportManagerResult(fact_table=fact_table, support_tables=support_tables)