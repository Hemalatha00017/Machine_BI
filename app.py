"""
Machine BI web application: upload CSV files, run the ETL, explore the results.

Start it with:  streamlit run app.py
"""

from __future__ import annotations

from datetime import time
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from machine_etl.exceptions import MachineETLError
from machine_etl.schemas.template import TEMPLATE_COLUMNS, TEMPLATE_FILENAME, template_csv
from machine_etl.web.service import RunSettings, UploadResult, process_uploads

SAMPLE_DIR = Path(__file__).resolve().parent / "data" / "sample"

# Fixed order, checked for colour-blind separation between neighbours.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
BLUE, ORANGE = SERIES[0], SERIES[1]


@st.cache_data(show_spinner="Running the ETL…", max_entries=8, ttl=3600)
def run_etl(files: tuple[tuple[str, bytes], ...], settings: RunSettings) -> UploadResult:
    return process_uploads(files, settings)


def settings_panel() -> RunSettings:
    """Sidebar controls for the business rules."""
    default = RunSettings()
    with st.sidebar:
        st.header("Settings")
        st.caption("Change these to match your plant. Results update straight away.")

        def time_pair(label: str, start: time, end: time) -> tuple[time, time]:
            st.markdown(f"**{label}**")
            left, right = st.columns(2)
            return (
                left.time_input("Start", start, key=f"{label}-start", step=300),
                right.time_input("End", end, key=f"{label}-end", step=300),
            )

        window = time_pair("Working window", default.window_start, default.window_end)
        shift_1 = time_pair("Shift 1", default.shift_1_start, default.shift_1_end)
        shift_2 = time_pair("Shift 2", default.shift_2_start, default.shift_2_end)
        optimum = st.number_input(
            "Optimum run time (minutes per day)", 1.0, 1440.0, default.optimum_minutes, 10.0
        )
        machines = st.text_input(
            "Machines with a quality bonus",
            default.bonus_machines,
            help="Names separated by commas. Use * for any text. Leave empty for no bonus.",
        )
        seconds = st.number_input(
            "Bonus seconds per quality record", 0.0, 3600.0, default.bonus_seconds, 5.0
        )
    return RunSettings(*window, *shift_1, *shift_2, optimum, machines, seconds)


def input_section() -> tuple[tuple[str, bytes], ...]:
    """Template download and file upload."""
    template, upload = st.columns(2, gap="large")
    with template:
        st.subheader("1. Get the template")
        st.write("Fill in one row for each machine record. Replace the example rows with your own.")
        st.download_button(
            "Download CSV template", template_csv(), TEMPLATE_FILENAME, "text/csv"
        )
        with st.expander("Column guide"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Column": c, "Required": "Yes" if r else "No", "Format": f, "Meaning": d}
                        for c, r, f, d in TEMPLATE_COLUMNS
                    ]
                ),
                hide_index=True,
            )
    with upload:
        st.subheader("2. Upload your files")
        uploaded = st.file_uploader(
            "Machine CSV files", type="csv", accept_multiple_files=True
        )
        use_sample = st.toggle("Use sample data instead", disabled=bool(uploaded))
    if uploaded:
        return tuple((file.name, file.getvalue()) for file in uploaded)
    if use_sample:
        return tuple((p.name, p.read_bytes()) for p in sorted(SAMPLE_DIR.glob("*.csv")))
    return ()


def bar_chart(data: pd.DataFrame, column: str, title: str, unit: str) -> alt.LayerChart:
    """Ranked horizontal bars with the value at the tip."""
    base = alt.Chart(data).encode(
        y=alt.Y("MachineName:N", sort="-x", title=None),
        x=alt.X(f"{column}:Q", title=unit, axis=alt.Axis(tickCount=5)),
        tooltip=[
            alt.Tooltip("MachineName:N", title="Machine"),
            alt.Tooltip(f"{column}:Q", title=unit, format=",.1f"),
        ],
    )
    bars = base.mark_bar(size=18, color=BLUE, cornerRadiusEnd=4)
    labels = base.mark_text(align="left", dx=5, color="#191919").encode(
        text=alt.Text(f"{column}:Q", format=",.1f")
    )
    return (bars + labels).properties(title=title, height=alt.Step(38))


def line_chart(
    data: pd.DataFrame, column: str, title: str, unit: str, machines: list[str]
) -> alt.Chart:
    """One line per machine. A machine keeps its colour when others are filtered out."""
    return (
        alt.Chart(data)
        .mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=70, filled=True))
        .encode(
            x=alt.X(
                "Date:T",
                title=None,
                axis=alt.Axis(format="%d %b", values=sorted(data["Date"].unique())[:: max(1, data["Date"].nunique() // 10)]),
                scale=alt.Scale(padding=20),
            ),
            y=alt.Y(f"{column}:Q", title=unit, scale=alt.Scale(zero=True)),
            color=alt.Color(
                "MachineName:N",
                title="Machine",
                scale=alt.Scale(domain=machines, range=SERIES[: len(machines)]),
                legend=alt.Legend(orient="bottom", columns=4),
            ),
            tooltip=[
                alt.Tooltip("MachineName:N", title="Machine"),
                alt.Tooltip("Date:T", format="%d %b %Y"),
                alt.Tooltip(f"{column}:Q", title=unit, format=",.1f"),
            ],
        )
        .properties(title=title, height=320)
    )


def summary_page(data: pd.DataFrame, by_machine: pd.DataFrame) -> None:
    cards = st.columns(4)
    cards[0].metric("Average utilisation", f"{data['AdjustedUtilizationPercent'].mean():.1f}%")
    cards[1].metric("Working time", f"{data['AdjustedMinutes'].sum() / 60:,.1f} h")
    cards[2].metric("Machine loss", f"{data['MachineLossMinutes'].sum():,.0f} min")
    cards[3].metric("Machines", data["MachineKey"].nunique())
    left, right = st.columns(2)
    left.altair_chart(
        bar_chart(by_machine, "AdjustedUtilizationPercent", "Average utilisation by machine", "Utilisation (%)")
    )
    right.altair_chart(
        bar_chart(by_machine, "AdjustedMinutes", "Working time by machine", "Minutes")
    )
    st.altair_chart(
        bar_chart(by_machine, "MachineLossMinutes", "Machine loss by machine", "Minutes")
    )


def performance_page(data: pd.DataFrame, machines: list[str]) -> None:
    shown = sorted(data["MachineName"].unique())
    domain = machines if len(machines) <= len(SERIES) else shown
    if len(domain) > len(SERIES):
        st.info(f"Select up to {len(SERIES)} machines to see the trend lines.")
    else:
        st.altair_chart(
            line_chart(data, "AdjustedUtilizationPercent", "Utilisation over time", "Utilisation (%)", domain)
        )
        st.altair_chart(
            line_chart(data, "AdjustedMinutes", "Daily working time", "Minutes", domain)
        )
    st.markdown("**Working minutes by machine and date**")
    matrix = data.pivot_table(
        index="MachineName", columns="Date", values="AdjustedMinutes", aggfunc="sum"
    )
    matrix.columns = [column.strftime("%d %b %Y") for column in matrix.columns]
    st.dataframe(matrix.rename_axis("Machine").style.format("{:,.1f}", na_rep="–"))


def shift_page(data: pd.DataFrame, by_machine: pd.DataFrame) -> None:
    cards = st.columns(3)
    cards[0].metric("Shift 1 delay", f"{data['MorningShiftDelayMinutes'].sum():,.0f} min")
    cards[1].metric("Shift 2 delay", f"{data['EveningShiftDelayMinutes'].sum():,.0f} min")
    cards[2].metric("Machine loss", f"{data['MachineLossMinutes'].sum():,.0f} min")

    idle = int(
        data["MorningShiftFirstStart"].isna().sum() + data["EveningShiftFirstStart"].isna().sum()
    )
    if idle:
        st.warning(
            f"{idle} shift(s) have no recorded start. They count as 0 minutes of delay, "
            "so the real loss may be higher."
        )

    delays = by_machine.rename(
        columns={"MorningShiftDelayMinutes": "Shift 1", "EveningShiftDelayMinutes": "Shift 2"}
    ).melt("MachineName", ["Shift 1", "Shift 2"], "Shift", "Minutes")
    left, right = st.columns(2)
    left.altair_chart(
        alt.Chart(delays)
        .mark_bar(size=18, stroke="#ffffff", strokeWidth=2)
        .encode(
            y=alt.Y("MachineName:N", sort="-x", title=None),
            x=alt.X("Minutes:Q", title="Minutes"),
            color=alt.Color(
                "Shift:N",
                title=None,
                scale=alt.Scale(domain=["Shift 1", "Shift 2"], range=[BLUE, ORANGE]),
                legend=alt.Legend(orient="bottom"),
            ),
            order=alt.Order("Shift:N"),
            tooltip=[
                alt.Tooltip("MachineName:N", title="Machine"),
                "Shift:N",
                alt.Tooltip("Minutes:Q", format=",.1f"),
            ],
        )
        .properties(title="Start delay by machine and shift", height=300)
    )
    points = alt.Chart(by_machine).encode(
        x=alt.X("AdjustedMinutes:Q", title="Working time (minutes)", scale=alt.Scale(zero=False, padding=40)),
        y=alt.Y("MachineLossMinutes:Q", title="Machine loss (minutes)", scale=alt.Scale(zero=True, nice=True)),
        tooltip=[
            alt.Tooltip("MachineName:N", title="Machine"),
            alt.Tooltip("AdjustedMinutes:Q", title="Working minutes", format=",.1f"),
            alt.Tooltip("MachineLossMinutes:Q", title="Loss minutes", format=",.1f"),
        ],
    )
    right.altair_chart(
        (
            points.mark_circle(size=110, color=BLUE, opacity=1)
            + points.mark_text(dy=-13, color="#191919").encode(text="MachineName:N")
        ).properties(title="Machine loss against working time", height=300)
    )


def dashboard(result: UploadResult) -> None:
    fact = result.fact_table.copy()
    fact["Date"] = pd.to_datetime(fact["Date"])
    machines = sorted(fact["MachineName"].unique())
    first, last = fact["Date"].min().date(), fact["Date"].max().date()

    st.subheader("3. Explore the dashboard")
    date_box, machine_box = st.columns([1, 2])
    period = date_box.date_input(
        "Dates", (first, last), min_value=first, max_value=last, format="DD/MM/YYYY"
    )
    chosen = machine_box.multiselect("Machines", machines, placeholder="All machines")
    if len(period) != 2:
        st.info("Select an end date to continue.")
        return
    data = fact[
        fact["Date"].between(pd.Timestamp(period[0]), pd.Timestamp(period[1]))
        & fact["MachineName"].isin(chosen or machines)
    ]
    if data.empty:
        st.info("No records match these filters.")
        return

    by_machine = data.groupby("MachineName", as_index=False).agg(
        {
            "AdjustedUtilizationPercent": "mean",
            "AdjustedMinutes": "sum",
            "MachineLossMinutes": "sum",
            "MorningShiftDelayMinutes": "sum",
            "EveningShiftDelayMinutes": "sum",
        }
    )
    summary, performance, shifts, table = st.tabs(
        ["Executive summary", "Machine performance", "Shift and loss", "Data"]
    )
    with summary:
        summary_page(data, by_machine)
    with performance:
        performance_page(data, machines)
    with shifts:
        shift_page(data, by_machine)
    with table:
        st.dataframe(
            data,
            hide_index=True,
            column_config={"Date": st.column_config.DateColumn(format="DD/MM/YYYY")},
        )


def main() -> None:
    st.set_page_config(page_title="Machine BI", layout="wide")
    st.title("Machine BI")
    st.write("Upload machine run-time files to see utilisation, working time and shift delays.")

    settings = settings_panel()
    files = input_section()
    problems = settings.problems()
    if problems:
        for problem in problems:
            st.error(problem)
        return
    if not files:
        return

    try:
        result = run_etl(files, settings)
    except MachineETLError as exc:
        st.error(str(exc))
        return

    for warning in result.warnings:
        st.warning(warning)
    with st.expander(f"Files processed ({len(result.file_summary)})"):
        st.dataframe(result.file_summary, hide_index=True)

    st.divider()
    dashboard(result)
    st.divider()
    st.subheader("4. Take the data to Power BI")
    st.write("The download holds the fact table, date and machine dimensions, refresh details and an Excel copy.")
    st.download_button(
        "Download Power BI dataset", result.dataset_zip, "machine_bi_dataset.zip", "application/zip"
    )


main()
