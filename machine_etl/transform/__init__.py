"""Business-rule transformation layer."""

from machine_etl.transform.enricher import RowEnricher
from machine_etl.transform.machine_rules import MachineRuleMatcher
from machine_etl.transform.shift_analyzer import (
    MachineDayShiftResult,
    ShiftAnalyzer,
    ShiftDelayResult,
)
from machine_etl.transform.working_time import WorkingTimeCalculator

__all__ = [
    "MachineDayShiftResult",
    "MachineRuleMatcher",
    "RowEnricher",
    "ShiftAnalyzer",
    "ShiftDelayResult",
    "WorkingTimeCalculator",
]

def __getattr__(name: str):
    if name == "MachineNameResolver":
        from machine_etl.transform.normalizer import MachineNameResolver
        return MachineNameResolver
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
