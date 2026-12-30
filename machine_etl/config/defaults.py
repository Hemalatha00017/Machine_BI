"""Default application configuration values."""

from datetime import time

from machine_etl.config.models import (
    AppConfig,
    ColumnMappingConfig,
    CsvReaderConfig,
    MachineNameConfig,
    MachineRuleConfig,
    OutputConfig,
    ShiftConfig,
    TimeWindowConfig,
    WorkingTimeConfig,
)


def default_config() -> AppConfig:
    """Return production-default configuration matching current business rules."""
    return AppConfig(
        workday_window=TimeWindowConfig(
            start=time(6, 0),
            end=time(23, 0),
        ),
        shifts=(
            ShiftConfig(
                name="shift_1",
                label="Shift 1",
                start=time(6, 0),
                end=time(14, 30),
            ),
            ShiftConfig(
                name="shift_2",
                label="Shift 2",
                start=time(14, 40),
                end=time(23, 0),
            ),
        ),
        working_time=WorkingTimeConfig(
            optimum_runtime_minutes=900.0,
            actual_quality_seconds_per_count=30.0,
        ),
        machine_rules=(
            MachineRuleConfig(
                name="example_laminator",
                machine_patterns=("laminator*",),
                use_actual_quality_bonus=True,
                actual_quality_value=1,
                multiplier_seconds=30.0,
            ),
        ),
        machine_names=MachineNameConfig(
            prefer_columns=("actualmachinename", "machinename"),
            strip_filename_suffix_pattern=r"_\d{6,8}.*|_Processing.*",
        ),
        csv_reader=CsvReaderConfig(),
        columns=ColumnMappingConfig(),
        output=OutputConfig(),
    )
