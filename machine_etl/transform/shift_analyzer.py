"""Two-shift delay and machine-loss analysis."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Sequence

import pandas as pd

from machine_etl.config.models import AppConfig, ShiftAnalysisConfig, ShiftConfig
from machine_etl.utils.datetime_utils import combine_date_and_time


@dataclass(frozen=True)
class ShiftDelayResult:
    """Delay metrics for a single shift on one machine-date."""

    shift_name: str
    shift_label: str
    first_start: datetime | None
    delay_minutes: float


@dataclass(frozen=True)
class MachineDayShiftResult:
    """Combined shift delay results and total machine loss for one machine-date."""

    machine_name: str
    machine_key: str
    production_date: object
    shift_results: tuple[ShiftDelayResult, ...]

    @property
    def machine_loss_minutes(self) -> float:
        """Sum of shift delays (minutes)."""
        return sum(s.delay_minutes for s in self.shift_results)

    def to_record(self) -> dict[str, object]:
        """
        Flatten to a dictionary mergeable into the aggregated dataset.

        Emits both config-driven keys (``{shift.name}_first_start``) and
        positional aliases (``shift1_first_start``, ``shift2_first_start``, …).
        """
        record: dict[str, object] = {
            "machine_name": self.machine_name,
            "machine_key": self.machine_key,
            "production_date": self.production_date,
            "machine_loss_minutes": self.machine_loss_minutes,
        }
        for index, shift_result in enumerate(self.shift_results, start=1):
            record[f"{shift_result.shift_name}_first_start"] = shift_result.first_start
            record[f"{shift_result.shift_name}_delay_minutes"] = shift_result.delay_minutes
            record[f"shift{index}_first_start"] = shift_result.first_start
            record[f"shift{index}_delay_minutes"] = shift_result.delay_minutes
        return record


class ShiftAnalyzer:
    """
    Compute per-shift first start time, delay, and total machine loss.

    For each configured shift on a machine-date:
      - Find the earliest ``start_datetime`` that falls inside the shift window
      - ``delay_minutes`` = minutes from scheduled shift start to first start
      - When no activity exists in the shift, ``first_start`` is null and
        ``delay_minutes`` uses ``ShiftAnalysisConfig.missing_shift_delay_minutes``
    """

    def __init__(
        self,
        shifts: Sequence[ShiftConfig],
        analysis_config: ShiftAnalysisConfig,
    ) -> None:
        self._shifts = tuple(shifts)
        self._missing_shift_delay = analysis_config.missing_shift_delay_minutes

    @classmethod
    def from_config(cls, config: AppConfig) -> ShiftAnalyzer:
        """Factory from root application config."""
        return cls(config.shifts, config.shift_analysis)

    def shift_window_bounds(
        self,
        target_date: date,
        shift: ShiftConfig,
    ) -> tuple[pd.Timestamp, pd.Timestamp]:
        """Return inclusive [start, end] timestamps for a shift on a calendar day."""
        dates = pd.Series([target_date])
        start = combine_date_and_time(dates, shift.start).iloc[0]
        end = combine_date_and_time(dates, shift.end).iloc[0]
        return start, end

    def assign_shift(
        self,
        timestamps: pd.Series,
        target_dates: pd.Series,
    ) -> pd.Series:
        """
        Map each timestamp to a shift name based on clock time and target date.

        Rows outside all shift windows receive an empty string. When shifts
        overlap (not expected), the first matching shift in config order wins.
        """
        result = pd.Series("", index=timestamps.index, dtype="object")
        ts = pd.to_datetime(timestamps)

        for shift in self._shifts:
            shift_start = combine_date_and_time(target_dates, shift.start)
            shift_end = combine_date_and_time(target_dates, shift.end)
            in_shift = (ts >= shift_start) & (ts <= shift_end)
            unassigned = result == ""
            result.loc[in_shift & unassigned] = shift.name

        return result

    def _starts_in_shift(
        self,
        timestamps: pd.Series,
        target_date: date,
        shift: ShiftConfig,
    ) -> pd.Series:
        """Boolean mask for rows whose start falls inside the shift window."""
        ts = pd.to_datetime(timestamps)
        shift_start, shift_end = self.shift_window_bounds(target_date, shift)
        return (ts >= shift_start) & (ts <= shift_end)

    def compute_shift_delay(
        self,
        group: pd.DataFrame,
        shift: ShiftConfig,
        target_date: date,
    ) -> ShiftDelayResult:
        """Compute delay metrics for one shift within a machine-date group."""
        if group.empty or "start_datetime" not in group.columns:
            return ShiftDelayResult(
                shift_name=shift.name,
                shift_label=shift.label,
                first_start=None,
                delay_minutes=self._missing_shift_delay,
            )

        mask = self._starts_in_shift(group["start_datetime"], target_date, shift)
        if not mask.any():
            return ShiftDelayResult(
                shift_name=shift.name,
                shift_label=shift.label,
                first_start=None,
                delay_minutes=self._missing_shift_delay,
            )

        first_start = pd.to_datetime(group.loc[mask, "start_datetime"]).min()
        shift_start, _ = self.shift_window_bounds(target_date, shift)
        delay_minutes = max(
            0.0,
            (first_start - shift_start).total_seconds() / 60.0,
        )
        return ShiftDelayResult(
            shift_name=shift.name,
            shift_label=shift.label,
            first_start=first_start.to_pydatetime(),
            delay_minutes=round(delay_minutes, 2),
        )

    def analyze_group(
        self,
        group: pd.DataFrame,
        *,
        machine_name: str,
        machine_key: str,
        target_date: date,
    ) -> MachineDayShiftResult:
        """Analyze all configured shifts for one machine-date dataframe group."""
        shift_results = tuple(
            self.compute_shift_delay(group, shift, target_date)
            for shift in self._shifts
        )
        return MachineDayShiftResult(
            machine_name=machine_name,
            machine_key=machine_key,
            production_date=target_date,
            shift_results=shift_results,
        )

    def add_shift_columns(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add ``shift_name`` column to enriched row-level dataframe."""
        if df.empty:
            return df.copy()
        result = df.copy()
        target_dates = pd.to_datetime(result["target_date"]).dt.date
        result["shift_name"] = self.assign_shift(
            result["start_datetime"],
            pd.Series(target_dates, index=result.index),
        )
        return result

    def analyze_dataframe(
        self,
        enriched: pd.DataFrame,
        *,
        selected_date: date | None = None,
    ) -> pd.DataFrame:
        """
        Compute shift metrics for every machine-date group in an enriched frame.

        Returns a dataframe keyed by (machine_name, machine_key, production_date)
        with config-driven and positional shift columns plus machine_loss_minutes.
        """
        if enriched.empty:
            return pd.DataFrame(columns=list(self._output_columns()))

        data = enriched.copy()
        if selected_date is not None:
            data = data[data["target_date"] == selected_date]
        if data.empty:
            return pd.DataFrame(columns=list(self._output_columns()))

        records: list[dict[str, object]] = []
        grouped = data.groupby(["machine_name", "machine_key", "target_date"], dropna=False)
        for (machine_name, machine_key, target_date), group in grouped:
            result = self.analyze_group(
                group,
                machine_name=str(machine_name),
                machine_key=str(machine_key),
                target_date=target_date,
            )
            records.append(result.to_record())

        frame = pd.DataFrame(records)
        return frame[list(self._output_columns())].sort_values(
            ["production_date", "machine_name"]
        ).reset_index(drop=True)

    def _output_columns(self) -> tuple[str, ...]:
        """Column order for shift metrics output."""
        columns: list[str] = [
            "production_date",
            "machine_name",
            "machine_key",
        ]
        for shift in self._shifts:
            columns.extend(
                [
                    f"{shift.name}_first_start",
                    f"{shift.name}_delay_minutes",
                ]
            )
        for index in range(1, len(self._shifts) + 1):
            columns.extend(
                [
                    f"shift{index}_first_start",
                    f"shift{index}_delay_minutes",
                ]
            )
        columns.append("machine_loss_minutes")
        return tuple(columns)
