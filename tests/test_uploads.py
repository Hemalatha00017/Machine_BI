"""End-to-end checks of the upload flow, the template and the output folders."""

import io
import zipfile
from datetime import time
from pathlib import Path

import pandas as pd
import pytest

import run_etl
from machine_etl.exceptions import AllFilesSkippedError, ConfigurationError
from machine_etl.schemas.template import TEMPLATE_FILENAME, template_csv
from machine_etl.web.service import RunSettings, process_uploads

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = template_csv().encode()


def test_template_is_accepted_as_input():
    row = process_uploads([("shift.csv", TEMPLATE)]).fact_table.iloc[0]
    assert row["MachineName"] == "MACHINE-1"
    assert row["AdjustedMinutes"] == 50 + 40 + 75
    assert (row["MorningShiftDelayMinutes"], row["EveningShiftDelayMinutes"]) == (10, 5)


def test_committed_template_matches_the_code():
    assert (ROOT / "data/template" / TEMPLATE_FILENAME).read_bytes() == TEMPLATE


def test_settings_change_the_result():
    settings = RunSettings(
        window_start=time(7, 0), optimum_minutes=330, bonus_machines="machine*", bonus_seconds=60
    )
    row = process_uploads([("a.csv", TEMPLATE)], settings).fact_table.iloc[0]
    assert row["NormalWorkingSeconds"] == (40 + 75) * 60
    assert row["ActualQualityRowCount"] == 2
    assert row["AdjustedUtilizationPercent"] == round(117 / 330 * 100, 1)


def test_invalid_settings_are_rejected():
    with pytest.raises(ConfigurationError):
        process_uploads([("a.csv", TEMPLATE)], RunSettings(shift_2_start=time(10, 0)))


def test_duplicates_count_once_and_equal_names_are_kept_apart():
    other = TEMPLATE.replace(b"MACHINE-1", b"MACHINE-2")
    result = process_uploads([("a.csv", TEMPLATE), ("b.csv", TEMPLATE), ("a.csv", other)])
    assert list(result.fact_table["AdjustedMinutes"]) == [165, 165]
    assert any("same content" in warning for warning in result.warnings)


def test_one_file_can_hold_several_machines():
    content = b"""StartDateTime,WorkingTime,MachineName
29-06-2026 06:10:00,00:50:00,PRESS-1
29-06-2026 07:10:00,00:50:00,PRESS-1
29-06-2026 08:10:00,00:10:00,Press 1
29-06-2026 08:10:00,00:30:00,CUTTER-1
"""
    fact = process_uploads([("mixed.csv", content)]).fact_table
    assert dict(zip(fact["MachineName"], fact["AdjustedMinutes"])) == {
        "PRESS-1": 110,
        "CUTTER-1": 30,
    }


def test_bad_file_is_reported_and_the_rest_processed():
    result = process_uploads([("good.csv", TEMPLATE), ("bad.csv", b"a,b\n1,2\n")])
    assert list(result.file_summary["Status"]) == ["Processed", "Skipped"]
    assert any(warning.startswith("bad.csv") for warning in result.warnings)
    with pytest.raises(AllFilesSkippedError, match="bad.csv"):
        process_uploads([("bad.csv", b"a,b\n1,2\n")])


def test_dataset_holds_every_table_and_no_folder_names():
    archive = zipfile.ZipFile(io.BytesIO(process_uploads([("a.csv", TEMPLATE)]).dataset_zip))
    assert set(archive.namelist()) == {
        "machine_fact_table.csv",
        "dim_date.csv",
        "dim_machine.csv",
        "refresh_metadata.csv",
        "machine_production_history.xlsx",
    }
    fact = pd.read_csv(archive.open("machine_fact_table.csv"))
    assert list(fact["SourceFiles"]) == ["a.csv"]


def test_command_line_writes_to_the_chosen_folders(tmp_path):
    source = tmp_path / "a.csv"
    source.write_bytes(TEMPLATE)
    arguments = ["--csv", str(source), "--output-dir", str(tmp_path / "out")]
    assert run_etl.main(arguments) == 0
    assert run_etl.main([*arguments, "--data-output-dir", str(tmp_path / "bi")]) == 0
    assert (tmp_path / "out/machine_production_history.xlsx").is_file()
    assert (tmp_path / "out/data_output/machine_fact_table.csv").is_file()
    assert len(pd.read_csv(tmp_path / "bi/data_output/machine_fact_table.csv")) == 1
    assert run_etl.main(arguments) == 0
    assert len(pd.read_csv(tmp_path / "out/data_output/machine_fact_table.csv")) == 1
