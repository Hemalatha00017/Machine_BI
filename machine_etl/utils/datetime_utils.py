"""Datetime parsing and time-window helpers."""

from __future__ import annotations

from datetime import date, datetime, time

import pandas as pd

from machine_etl.config.models import AppConfig, TimeWindowConfig


def parse_datetime_series(
    series: pd.Series,
    formats: tuple[str, ...],
    year_min: int,
    year_max: int,
) -> pd.Series:
    """
    Vectorized datetime parsing with year-range guard.

    Tries explicit formats first, then falls back to pandas mixed parsing.
    Returns a datetime64 Series aligned to the input index.
    """
    result = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    s_str = series.fillna("").astype(str).str.strip()
    yr_str = s_str.str.extract(r"(?<!\d)(\d{4})(?!\d)", expand=False)
    yr_num = pd.to_numeric(yr_str, errors="coerce")
    in_range = (
        (yr_num >= year_min)
        & (yr_num <= year_max)
        & series.notna()
        & (s_str != "")
        & (s_str.str.lower() != "nan")
    )
    if not in_range.any():
        return result

    remaining = series[in_range].copy()
    for fmt in formats:
        todo = remaining.notna()
        if not todo.any():
            break
        parsed = pd.to_datetime(remaining[todo], format=fmt, errors="coerce")
        good = parsed.dropna()
        if not good.empty:
            result.loc[good.index] = good.values
            remaining.loc[good.index] = pd.NaT

    still_nat = result.isna() & in_range
    if still_nat.any():
        try:
            parsed = pd.to_datetime(
                series[still_nat],
                format="mixed",
                dayfirst=True,
                errors="coerce",
            )
        except TypeError:
            parsed = pd.to_datetime(series[still_nat], dayfirst=True, errors="coerce")
        good = parsed.dropna()
        if not good.empty:
            result.loc[good.index] = good.values

    return result


def combine_date_and_time(target_dates: pd.Series, clock: time) -> pd.Series:
    """Combine per-row dates with a fixed clock time."""
    date_str = pd.to_datetime(target_dates).dt.strftime("%Y-%m-%d")
    time_str = clock.strftime("%H:%M:%S")
    return pd.to_datetime(date_str + " " + time_str)


def clip_intervals_to_window(
    start: pd.Series,
    end: pd.Series,
    target_dates: pd.Series,
    window: TimeWindowConfig,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """
    Clip record intervals to the workday window on each row's target date.

    Returns:
        (overlap_start, overlap_end, overlap_seconds)
    """
    window_start = combine_date_and_time(target_dates, window.start)
    window_end = combine_date_and_time(target_dates, window.end)

    overlap_start = pd.concat([start, window_start], axis=1).max(axis=1)
    overlap_end = pd.concat([end, window_end], axis=1).min(axis=1)
    overlap_seconds = (overlap_end - overlap_start).dt.total_seconds()
    overlap_seconds = overlap_seconds.clip(lower=0).fillna(0.0)
    return overlap_start, overlap_end, overlap_seconds


def intervals_overlap_calendar_day(
    start: pd.Series,
    end: pd.Series,
    target_dates: pd.Series,
) -> pd.Series:
    """True when [start, end] overlaps the calendar day of each target_date."""
    day_start = pd.to_datetime(target_dates).dt.normalize()
    day_end = day_start + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    return (start <= day_end) & (end >= day_start)


def is_within_time_window(
    timestamps: pd.Series,
    window: TimeWindowConfig,
) -> pd.Series:
    """Return a boolean mask for timestamps whose clock time falls within window."""
    clock = timestamps.dt.time
    start_seconds = window.start.hour * 3600 + window.start.minute * 60 + window.start.second
    end_seconds = window.end.hour * 3600 + window.end.minute * 60 + window.end.second
    ts_seconds = (
        timestamps.dt.hour * 3600
        + timestamps.dt.minute * 60
        + timestamps.dt.second
    )
    return (ts_seconds >= start_seconds) & (ts_seconds <= end_seconds)


def time_to_minutes_since_midnight(value: time) -> int:
    """Convert a time object to minutes since midnight."""
    return value.hour * 60 + value.minute


def seconds_to_hhmmss(total_seconds: float) -> str:
    """Format seconds as zero-padded HH:MM:SS."""
    total = int(round(total_seconds))
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def valid_year_bounds(config: AppConfig) -> tuple[int, int]:
    """Compute min/max valid years from config offsets and today's date."""
    today = date.today()
    return (
        today.year - config.csv_reader.valid_year_min_offset,
        today.year + config.csv_reader.valid_year_max_offset,
    )
