"""Aggregation layer."""

from machine_etl.aggregate.aggregator import MachineDateAggregator
from machine_etl.aggregate.shift_aggregator import ShiftAggregator
from machine_etl.aggregate.working_time_aggregator import WorkingTimeAggregator

__all__ = [
    "MachineDateAggregator",
    "ShiftAggregator",
    "WorkingTimeAggregator",
]
