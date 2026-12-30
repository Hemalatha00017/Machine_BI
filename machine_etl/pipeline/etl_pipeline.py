"""Top-level ETL orchestrator connecting all pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Sequence

from machine_etl.aggregate.aggregator import MachineDateAggregator
from machine_etl.config.models import AppConfig
from machine_etl.exceptions import (
    AllFilesSkippedError,
    EmptyPipelineResultError,
    NoRecordsForDateError,
)
from machine_etl.export.export_manager import ExportManager
from machine_etl.export.powerbi import PowerBIExporter
from machine_etl.io.csv_reader import CSVProcessor
from machine_etl.pipeline.validation import (
    count_rows_for_date,
    detect_conflicting_machine_names,
    unify_machine_names,
)
from machine_etl.schemas.contracts import PipelineResult
from machine_etl.transform.enricher import RowEnricher

LogFn = Callable[[str], None]


@dataclass
class PipelineOptions:
    """Runtime options for a single ETL execution."""

    csv_files: Sequence[str | Path]
    # None => process every date present in the source CSVs (historical mode).
    # A specific date => filter/clip to that single production day.
    selected_date: date | None = None
    output_dir: Path | None = None

    # Reference workbook: the single retained Excel file, upserted by
    # machine+date across runs (see PowerBIExporter.export_historical).
    # No timestamped snapshot files (machine_production_YYYYMMDD_HHMMSS.*)
    # are written anywhere in this pipeline anymore.
    write_history_workbook: bool = True

    # Power BI dataset folder (machine_etl.export.export_manager.ExportManager):
    # machine_fact_table.csv, plus dim_date.csv / dim_machine.csv /
    # refresh_metadata.csv when write_support_tables is True. CSV-only by
    # design - this is the one folder Power BI should ever read from.
    write_fact_table: bool = True
    write_support_tables: bool = True
    fact_table_output_dir: Path | None = None

    raise_on_empty_result: bool = True
    log_fn: LogFn | None = None


@dataclass
class PipelineOutputs:
    """File paths produced by the export step - exactly the retained output set."""

    # Reference workbook (machine_production_history.xlsx).
    history_workbook: Path | None = None

    # Power BI dataset folder (data_output/) - CSV only.
    fact_table_csv: Path | None = None
    dim_date_csv: Path | None = None
    dim_machine_csv: Path | None = None
    refresh_metadata_csv: Path | None = None


class ETLPipeline:
    """
    End-to-end machine production ETL pipeline.

    Stages:
      1. CSVProcessor.read_files      → normalized dataframe
      2. RowEnricher.enrich           → enriched dataframe
      3. MachineDateAggregator        → aggregated dataframe
      4. PowerBIExporter              → Power BI-ready flat table + file export

    ``selected_date`` in ``PipelineOptions`` is optional. When provided, it
    filters/clips rows to that single production day. When omitted, every
    row keeps its own ``production_date`` as its ``target_date``, so the
    aggregator produces one row per machine per date across all dates
    present in the source CSVs - a full historical machine-date fact table
    in a single run.

    ``export_outputs`` writes exactly two things, both stable across runs:

    1. The reference workbook - ``machine_production_history.xlsx`` - via
       ``PowerBIExporter.export_historical`` (Excel only; upserted by
       machine+date on every run).
    2. The Power BI dataset folder - ``machine_fact_table.csv`` plus (when
       ``write_support_tables`` is True) ``dim_date.csv``, ``dim_machine.csv``,
       and ``refresh_metadata.csv`` - via
       ``machine_etl.export.export_manager.ExportManager`` (CSV only). This
       is the one folder Power BI should ever be pointed at.

    No timestamped snapshot files are written anywhere in this flow.

    """

    def __init__(
        self,
        config: AppConfig,
        *,
        csv_processor: CSVProcessor | None = None,
        enricher: RowEnricher | None = None,
        aggregator: MachineDateAggregator | None = None,
        powerbi_exporter: PowerBIExporter | None = None,
        export_manager: ExportManager | None = None,
    ) -> None:
        self._config = config
        self._csv_processor = csv_processor or CSVProcessor(config)
        self._enricher = enricher or RowEnricher.from_config(config)
        self._aggregator = aggregator or MachineDateAggregator.from_config(config)
        self._powerbi_exporter = powerbi_exporter or PowerBIExporter.from_config(config)
        self._export_manager = export_manager or ExportManager.from_config(
            config, powerbi_exporter=self._powerbi_exporter
        )

    def _log(self, options: PipelineOptions, message: str) -> None:
        if options.log_fn:
            options.log_fn(message)

    @property
    def export_manager(self) -> ExportManager:
        """
        Public accessor for the underlying ``ExportManager``.

        Lets callers (e.g. the GUI) preview stable output paths - such as
        ``export_manager.fact_table_csv_path(output_dir=...)`` - before or
        without running the pipeline, without reaching into a private
        attribute.
        """
        return self._export_manager

    def run(self, options: PipelineOptions) -> PipelineResult:
        """
        Execute the full ETL pipeline and return intermediate + final dataframes.

        Invalid CSV files are skipped with warnings. When ``raise_on_empty_result``
        is True, raises if no machine-date rows remain after filtering.
        """
        warnings: list[str] = []
        selected_date = options.selected_date

        self._log(options, f"Starting ETL for {len(options.csv_files)} CSV file(s)")
        if selected_date is not None:
            self._log(options, f"Selected date: {selected_date.isoformat()}")
        else:
            self._log(
                options,
                "No selected date provided - running in historical mode "
                "(one row per machine per date found in the source CSVs)",
            )

        ingestion = self._csv_processor.read_files(
            options.csv_files,
            date_filter=None,
            log_fn=options.log_fn,
        )
        normalized = ingestion.dataframe
        processed_files = ingestion.processed_files
        skipped_files = ingestion.skipped_files

        if skipped_files:
            for report in ingestion.file_reports:
                name = Path(report.source_file).name
                if report.error:
                    warnings.append(f"{name}: {report.error}")
                elif report.rows_kept == 0:
                    warnings.append(
                        f"{name}: no usable rows. Check that StartDateTime is "
                        "filled in and that RecordType is S."
                    )
        if not processed_files:
            raise AllFilesSkippedError(
                "All input CSV files failed ingestion. "
                f"Skipped: {len(skipped_files)} file(s). "
                + " ".join(warnings)
            )

        name_conflicts = detect_conflicting_machine_names(normalized)
        warnings.extend(name_conflicts)
        for warning in name_conflicts:
            self._log(options, f"WARNING: {warning}")

        normalized = unify_machine_names(normalized)

        enriched = self._enricher.enrich(normalized, selected_date=selected_date)
        if selected_date is not None and enriched.empty:
            message = f"No records overlap selected date {selected_date.isoformat()}"
            if options.raise_on_empty_result:
                raise NoRecordsForDateError(message)
            warnings.append(message)
            self._log(options, f"WARNING: {message}")

        aggregated = self._aggregator.aggregate(enriched, selected_date=selected_date)
        if aggregated.empty:
            message = "No machine-date rows produced after aggregation"
            if options.raise_on_empty_result:
                raise EmptyPipelineResultError(message)
            warnings.append(message)
            self._log(options, f"WARNING: {message}")

        powerbi = self._powerbi_exporter.to_powerbi_schema(aggregated)

        self._log(
            options,
            f"ETL complete: {len(aggregated)} machine-date row(s), "
            f"{count_rows_for_date(enriched, selected_date)} enriched row(s)",
        )

        return PipelineResult(
            normalized=normalized,
            enriched=enriched,
            aggregated=aggregated,
            powerbi=powerbi,
            processed_files=processed_files,
            skipped_files=skipped_files,
            selected_date=selected_date,
            warnings=tuple(warnings),
            file_reports=ingestion.file_reports,
        )

    def export_outputs(
        self,
        result: PipelineResult,
        options: PipelineOptions,
    ) -> PipelineOutputs:
        """Write the reference workbook and Power BI dataset from a completed run."""
        if result.powerbi.empty:
            self._log(options, "Skipping export: Power BI dataset is empty")
            return PipelineOutputs()

        history_workbook: Path | None = None
        if options.write_history_workbook:
            # Excel only - this is the single retained reference workbook.
            # No CSV/Parquet twin is written here; the Power BI dataset
            # folder below is the CSV source of truth.
            history_paths = self._powerbi_exporter.export_historical(
                result.aggregated,
                output_dir=options.output_dir,
                write_csv=False,
                write_excel=True,
                write_parquet=False,
            )
            history_workbook = history_paths.get("excel")

        # CSV only - no Excel duplicate of the fact table or support tables
        # is written, so the Power BI dataset folder never has more than one
        # file per table.
        fact_export = self._export_manager.export_all(
            result.aggregated,
            output_dir=options.fact_table_output_dir or options.output_dir,
            write_csv=options.write_fact_table,
            write_excel=False,
            write_support_tables=options.write_support_tables,
            csv_file_count=len(result.processed_files),
        )
        fact_table = fact_export.fact_table
        support_tables = fact_export.support_tables

        outputs = PipelineOutputs(
            history_workbook=history_workbook,
            fact_table_csv=fact_table.csv_path,
            dim_date_csv=support_tables.date_dimension_csv,
            dim_machine_csv=support_tables.machine_dimension_csv,
            refresh_metadata_csv=support_tables.refresh_metadata_csv,
        )

        if history_workbook:
            self._log(options, f"History workbook updated: {history_workbook}")
        if fact_table.csv_path:
            self._log(options, f"Fact table exported: {fact_table.csv_path}")
        for label, path in support_tables.paths.items():
            self._log(options, f"Support table exported ({label}): {path}")
        return outputs

    def run_and_export(
        self,
        options: PipelineOptions,
    ) -> tuple[PipelineResult, PipelineOutputs]:
        """Convenience: run pipeline then write configured outputs."""
        result = self.run(options)
        outputs = self.export_outputs(result, options)
        return result, outputs