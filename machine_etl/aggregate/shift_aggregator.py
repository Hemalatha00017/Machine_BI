"""Aggregate shift delay metrics to machine × date grain."""

from __future__ import annotations

from datetime import date

import pandas as pd

from machine_etl.config.models import AppConfig
from machine_etl.schemas.contracts import SHIFT_AGGREGATED_COLUMNS, AggregatedSchema, EnrichedSchema
from machine_etl.transform.shift_analyzer import ShiftAnalyzer

_SHIFT_STATIC_COLUMNS = (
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


class ShiftAggregator:
    """
    Produce per-machine-date shift delay metrics from enriched row data.

    Output can be merged with ``WorkingTimeAggregator`` results on
    (machine_name, machine_key, production_date).
    """

    def __init__(self, shift_analyzer: ShiftAnalyzer) -> None:
        self._analyzer = shift_analyzer

    @classmethod
    def from_config(cls, config: AppConfig) -> ShiftAggregator:
        """Factory from root application config."""
        return cls(ShiftAnalyzer.from_config(config))

    def aggregate(
        self,
        enriched: EnrichedSchema,
        *,
        selected_date: date | None = None,
    ) -> pd.DataFrame:
        """Return shift-level metrics for each machine-date group."""
        return self._analyzer.analyze_dataframe(
            enriched,
            selected_date=selected_date,
        )

    @staticmethod
    def merge_into_aggregated(
        working_time: pd.DataFrame,
        shift_metrics: pd.DataFrame,
    ) -> AggregatedSchema:
        """
        Left-join shift metrics onto a working-time aggregated dataframe.

        Missing shift values use null first-start and zero delay minutes.
        """
        if working_time.empty:
            return pd.DataFrame(columns=list(SHIFT_AGGREGATED_COLUMNS))

        merged = working_time.copy()
        merge_keys = ["production_date", "machine_name", "machine_key"]

        if not shift_metrics.empty:
            shift_cols = [
                c
                for c in shift_metrics.columns
                if c not in merge_keys
            ]
            merged = merged.merge(
                shift_metrics[merge_keys + shift_cols],
                on=merge_keys,
                how="left",
            )

        for col in _SHIFT_STATIC_COLUMNS:
            if col not in merged.columns:
                if col.endswith("_first_start"):
                    merged[col] = pd.NaT
                else:
                    merged[col] = 0.0

        delay_cols = [
            c
            for c in merged.columns
            if c.endswith("_delay_minutes") or c == "machine_loss_minutes"
        ]
        for col in delay_cols:
            merged[col] = merged[col].fillna(0.0)

        return merged[list(SHIFT_AGGREGATED_COLUMNS)]
