"""Orchestrate row-level enrichment across transformation components."""

from __future__ import annotations

from datetime import date

from machine_etl.config.models import AppConfig
from machine_etl.schemas.contracts import EnrichedSchema, NormalizedSchema
from machine_etl.transform.shift_analyzer import ShiftAnalyzer
from machine_etl.transform.working_time import WorkingTimeCalculator


class RowEnricher:
    """
    Apply working-time and shift-assignment rules to normalized ingestion output.
    """

    def __init__(
        self,
        working_time: WorkingTimeCalculator,
        shift_analyzer: ShiftAnalyzer,
    ) -> None:
        self._working_time = working_time
        self._shift_analyzer = shift_analyzer

    @classmethod
    def from_config(cls, config: AppConfig) -> RowEnricher:
        """Factory from root application config."""
        return cls(
            working_time=WorkingTimeCalculator.from_config(config),
            shift_analyzer=ShiftAnalyzer.from_config(config),
        )

    def enrich(
        self,
        normalized: NormalizedSchema,
        *,
        selected_date: date | None = None,
    ) -> EnrichedSchema:
        """
        Transform normalized rows into enriched rows.

        Applies working-time clipping/bonus then assigns each row to a shift.
        """
        enriched = self._working_time.enrich(normalized, selected_date=selected_date)
        return self._shift_analyzer.add_shift_columns(enriched)
