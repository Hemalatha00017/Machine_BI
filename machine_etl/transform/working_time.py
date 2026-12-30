"""Working-time calculation within configurable daily window."""

from __future__ import annotations

from datetime import date

import pandas as pd

from machine_etl.config.models import AppConfig, CsvReaderConfig, TimeWindowConfig, WorkingTimeConfig
from machine_etl.schemas.contracts import ENRICHED_COLUMNS
from machine_etl.transform.machine_rules import MachineRuleMatcher
from machine_etl.utils.datetime_utils import (
    clip_intervals_to_window,
    intervals_overlap_calendar_day,
    parse_datetime_series,
    valid_year_bounds,
)
from machine_etl.utils.time_parsing import parse_working_time_seconds
from machine_etl.utils.text_utils import normalize_machine_key, normalize_machine_name


class WorkingTimeCalculator:
    """
    Apply selected-date filtering, workday window clipping, and quality bonus.

    Business rules:
      - Clip each record interval to [target_date + window.start, target_date + window.end]
      - Derive end from StartDateTime + WorkingTime when EndDateTime is absent
      - For configured machines, rows with Actual Quality == target value earn
        a per-row bonus of ``multiplier_seconds``
    """

    def __init__(
        self,
        window: TimeWindowConfig,
        working_config: WorkingTimeConfig,
        csv_reader_config: CsvReaderConfig,
        rule_matcher: MachineRuleMatcher,
    ) -> None:
        self._window = window
        self._working_config = working_config
        self._csv_reader_config = csv_reader_config
        self._rule_matcher = rule_matcher
        self._year_min, self._year_max = valid_year_bounds_from_reader(csv_reader_config)

    @classmethod
    def from_config(cls, config: AppConfig) -> WorkingTimeCalculator:
        """Factory from root application config."""
        return cls(
            window=config.workday_window,
            working_config=config.working_time,
            csv_reader_config=config.csv_reader,
            rule_matcher=MachineRuleMatcher.from_config(config),
        )

    def _resolve_target_dates(
        self,
        df: pd.DataFrame,
        selected_date: date | None,
    ) -> pd.Series:
        """Assign the calendar date used for window clipping on each row."""
        if selected_date is not None:
            return pd.Series(selected_date, index=df.index)
        return pd.to_datetime(df["production_date"]).dt.date

    def _parse_end_datetime(self, df: pd.DataFrame) -> pd.Series:
        """Parse EndDateTime from raw values when present."""
        raw = df.get("end_datetime_raw", pd.Series("", index=df.index))
        return parse_datetime_series(
            raw,
            tuple(self._csv_reader_config.datetime_formats),
            self._year_min,
            self._year_max,
        )

    def _derive_interval_end(
        self,
        start: pd.Series,
        end: pd.Series,
        working_seconds: pd.Series,
    ) -> pd.Series:
        """Use parsed end when available, otherwise StartDateTime + WorkingTime."""
        derived = start + pd.to_timedelta(working_seconds, unit="s")
        return end.where(end.notna(), derived)

    def compute_working_seconds_raw(self, df: pd.DataFrame) -> pd.Series:
        """Parse WorkingTime strings to seconds (vectorized)."""
        return parse_working_time_seconds(df["working_time_raw"])

    def compute_interval_overlap_seconds(
        self,
        df: pd.DataFrame,
        *,
        selected_date: date | None = None,
    ) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
        """
        Compute clipped overlap seconds per row.

        Returns:
            (target_dates, overlap_start, overlap_end, normal_working_seconds)
        """
        target_dates = self._resolve_target_dates(df, selected_date)
        start = pd.to_datetime(df["start_datetime"])
        working_seconds = self.compute_working_seconds_raw(df)
        end = self._derive_interval_end(start, self._parse_end_datetime(df), working_seconds)

        overlap_start, overlap_end, overlap_seconds = clip_intervals_to_window(
            start,
            end,
            pd.Series(target_dates, index=df.index),
            self._window,
        )
        return target_dates, overlap_start, overlap_end, overlap_seconds

    def filter_to_selected_date(
        self,
        df: pd.DataFrame,
        *,
        selected_date: date | None = None,
    ) -> pd.DataFrame:
        """
        Keep rows whose runtime interval overlaps the target calendar day.

        When ``selected_date`` is None, each row is evaluated against its own
        ``production_date``.
        """
        if df.empty:
            return df.copy()

        target_dates = self._resolve_target_dates(df, selected_date)
        start = pd.to_datetime(df["start_datetime"])
        working_seconds = self.compute_working_seconds_raw(df)
        end = self._derive_interval_end(start, self._parse_end_datetime(df), working_seconds)

        mask = intervals_overlap_calendar_day(
            start,
            end,
            pd.Series(target_dates, index=df.index),
        )
        return df.loc[mask].copy()

    def _effective_machine_identity(
        self,
        df: pd.DataFrame,
    ) -> tuple[pd.Series, pd.Series]:
        """Resolve per-row machine name/key, preferring row-level CSV values."""
        raw = df["machine_name_raw"].fillna("").astype(str).str.strip()
        has_raw = raw != ""
        names = df["machine_name"].astype(str).copy()
        keys = df["machine_key"].astype(str).copy()
        if has_raw.any():
            names.loc[has_raw] = raw.loc[has_raw].map(
                lambda value: normalize_machine_name(value)
            )
            keys.loc[has_raw] = raw.loc[has_raw].map(normalize_machine_key)
        return names, keys

    def compute_quality_bonus_seconds(self, df: pd.DataFrame) -> pd.Series:
        """
        Return per-row bonus seconds from Actual Quality rules.

        Zero for machines without a matching rule or non-matching quality values.
        """
        bonus = pd.Series(0.0, index=df.index, dtype="float64")
        if df.empty:
            return bonus

        quality_numeric = pd.to_numeric(df["actual_quality_raw"], errors="coerce")
        machine_names, machine_keys = self._effective_machine_identity(df)

        for _, machine_row in (
            pd.DataFrame({"machine_name": machine_names, "machine_key": machine_keys})
            .drop_duplicates()
            .iterrows()
        ):
            row_name = str(machine_row["machine_name"])
            row_key = str(machine_row["machine_key"])
            rule = self._rule_matcher.quality_rule_for(row_name, row_key)
            if rule is None:
                continue
            row_mask = (machine_names == row_name) & (machine_keys == row_key)
            quality_mask = quality_numeric == rule.actual_quality_value
            multiplier = self._rule_matcher.quality_multiplier_seconds(
                row_name,
                row_key,
            )
            bonus.loc[row_mask & quality_mask] = multiplier

        return bonus

    def enrich(
        self,
        df: pd.DataFrame,
        *,
        selected_date: date | None = None,
    ) -> pd.DataFrame:
        """
        Add working-time columns to a normalized dataframe.

        Produces columns defined in ENRICHED_COLUMNS.
        """
        if df.empty:
            return pd.DataFrame(columns=list(ENRICHED_COLUMNS))

        working = df.copy()
        working = self.filter_to_selected_date(working, selected_date=selected_date)
        if working.empty:
            return pd.DataFrame(columns=list(ENRICHED_COLUMNS))

        target_dates, overlap_start, overlap_end, normal_seconds = (
            self.compute_interval_overlap_seconds(
                working,
                selected_date=selected_date,
            )
        )
        quality_bonus = self.compute_quality_bonus_seconds(working)
        adjusted_seconds = normal_seconds + quality_bonus

        working["target_date"] = target_dates.values
        working["end_datetime"] = self._derive_interval_end(
            pd.to_datetime(working["start_datetime"]),
            self._parse_end_datetime(working),
            self.compute_working_seconds_raw(working),
        )
        working["working_seconds_raw"] = self.compute_working_seconds_raw(working)
        working["overlap_start_datetime"] = overlap_start
        working["overlap_end_datetime"] = overlap_end
        working["in_workday_window"] = normal_seconds > 0
        working["normal_working_seconds"] = normal_seconds
        working["actual_quality_bonus_seconds"] = quality_bonus
        working["adjusted_working_seconds"] = adjusted_seconds
        working["shift_name"] = ""

        return working[list(ENRICHED_COLUMNS)].reset_index(drop=True)


def valid_year_bounds_from_reader(csv_reader_config: CsvReaderConfig) -> tuple[int, int]:
    """Year bounds helper without requiring a full AppConfig."""
    today = date.today()
    return (
        today.year - csv_reader_config.valid_year_min_offset,
        today.year + csv_reader_config.valid_year_max_offset,
    )
