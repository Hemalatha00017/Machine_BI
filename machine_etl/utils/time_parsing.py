"""Vectorized parsing of WorkingTime strings."""

from __future__ import annotations

import pandas as pd

_WORKING_TIME_PATTERN = r"^\d{1,3}:\d{2}:\d{2}$"


def parse_working_time_seconds(series: pd.Series) -> pd.Series:
    """
    Parse HH:MM:SS-like WorkingTime values to seconds (vectorized).

    Invalid or blank values return 0.0.
    """
    cleaned = series.fillna("").astype(str).str.strip()
    valid = cleaned.str.match(_WORKING_TIME_PATTERN)
    result = pd.Series(0.0, index=series.index, dtype="float64")
    if not valid.any():
        return result
    timedeltas = pd.to_timedelta(cleaned[valid], errors="coerce")
    result.loc[valid] = timedeltas.dt.total_seconds()
    return result.fillna(0.0)
