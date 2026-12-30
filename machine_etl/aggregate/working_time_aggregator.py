"""Aggregate enriched rows to machine × date grain."""

from __future__ import annotations

from datetime import date

import pandas as pd

from machine_etl.config.models import AppConfig
from machine_etl.schemas.contracts import WORKING_TIME_AGGREGATED_COLUMNS, AggregatedSchema, EnrichedSchema
from machine_etl.utils.datetime_utils import seconds_to_hhmmss


class WorkingTimeAggregator:
    """
    Roll up enriched row-level data to one row per (machine_name, target_date).

    Produces normal/adjusted working seconds, quality bonus totals, minutes,
    HH:MM:SS, and utilization percentage. Shift-delay fields are not populated
    in this step.
    """

    def __init__(self, config: AppConfig) -> None:
        self._optimum_minutes = config.working_time.optimum_runtime_minutes

    @classmethod
    def from_config(cls, config: AppConfig) -> WorkingTimeAggregator:
        """Factory from root application config."""
        return cls(config)

    def aggregate(
        self,
        enriched: EnrichedSchema,
        *,
        selected_date: date | None = None,
    ) -> AggregatedSchema:
        """Group enriched rows and produce machine-date working-time metrics."""
        if enriched.empty:
            return pd.DataFrame(columns=list(WORKING_TIME_AGGREGATED_COLUMNS))

        data = enriched.copy()
        if selected_date is not None:
            data = data[data["target_date"] == selected_date]
        if data.empty:
            return pd.DataFrame(columns=list(WORKING_TIME_AGGREGATED_COLUMNS))

        grouped = data.groupby(["machine_name", "machine_key", "target_date"], dropna=False)
        records: list[dict[str, object]] = []

        for (machine_name, machine_key, target_date), group in grouped:
            normal_seconds = float(group["normal_working_seconds"].sum())
            bonus_seconds = float(group["actual_quality_bonus_seconds"].sum())
            adjusted_seconds = float(group["adjusted_working_seconds"].sum())
            minutes = round(adjusted_seconds / 60.0, 2)
            utilization = (
                round((minutes / self._optimum_minutes) * 100.0, 1)
                if self._optimum_minutes > 0
                else 0.0
            )
            source_files = sorted(set(group["source_file"].astype(str)))
            records.append(
                {
                    "production_date": target_date,
                    "machine_name": machine_name,
                    "machine_key": machine_key,
                    "source_files": "|".join(source_files),
                    "source_file_count": len(source_files),
                    "row_count": int(len(group)),
                    "valid_record_count": int((group["normal_working_seconds"] > 0).sum()),
                    "normal_working_seconds": normal_seconds,
                    "actual_quality_bonus_seconds": bonus_seconds,
                    "adjusted_working_seconds": adjusted_seconds,
                    "working_minutes": minutes,
                    "working_hhmmss": seconds_to_hhmmss(adjusted_seconds),
                    "actual_quality_row_count": int(
                        (group["actual_quality_bonus_seconds"] > 0).sum()
                    ),
                    "optimum_runtime_minutes": self._optimum_minutes,
                    "utilization_pct": utilization,
                }
            )

        result = pd.DataFrame(records)
        return result[list(WORKING_TIME_AGGREGATED_COLUMNS)].sort_values(
            ["production_date", "machine_name"]
        ).reset_index(drop=True)
