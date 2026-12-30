"""Aggregate enriched rows to machine × date grain."""

from __future__ import annotations

from datetime import date

import pandas as pd

from machine_etl.aggregate.shift_aggregator import ShiftAggregator
from machine_etl.aggregate.working_time_aggregator import WorkingTimeAggregator
from machine_etl.config.models import AppConfig
from machine_etl.schemas.contracts import AGGREGATED_COLUMNS, AggregatedSchema, EnrichedSchema


class MachineDateAggregator:
    """
    Roll up enriched row-level data to one row per (machine_name, production_date).

    Combines working-time metrics and shift-delay metrics into the full
    aggregated schema.
    """

    def __init__(
        self,
        working_time_aggregator: WorkingTimeAggregator,
        shift_aggregator: ShiftAggregator,
    ) -> None:
        self._working_time = working_time_aggregator
        self._shift = shift_aggregator

    @classmethod
    def from_config(cls, config: AppConfig) -> MachineDateAggregator:
        """Factory from root application config."""
        return cls(
            WorkingTimeAggregator.from_config(config),
            ShiftAggregator.from_config(config),
        )

    def aggregate(
        self,
        enriched: EnrichedSchema,
        *,
        selected_date: date | None = None,
    ) -> AggregatedSchema:
        """Group enriched rows and produce the full aggregated output schema."""
        working = self._working_time.aggregate(enriched, selected_date=selected_date)
        shift_metrics = self._shift.aggregate(enriched, selected_date=selected_date)
        return ShiftAggregator.merge_into_aggregated(working, shift_metrics)
