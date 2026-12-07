"""Shared chart definitions for the Streamlit app and the self-contained HTML view."""

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go


EXPORT = Path(__file__).resolve().parents[1] / "data" / "processed" / "hourly_rides.csv"
WEATHER = {"Dry": "#bd843f", "Wet": "#357b8c"}
RIDERS = {"Member": "#206754", "Casual": "#ae513b"}


@dataclass
class Comparison:
    evening: pd.DataFrame
    profile: pd.DataFrame
    wet_change: pd.Series
    hours: pd.Series


def load_comparison(path=EXPORT):
    raw = pd.read_csv(path, parse_dates=["HOUR_LOCAL"])
    data = raw.loc[raw["IS_WEEKDAY"] & raw["WEATHER_CONDITION"].isin(WEATHER)].copy()
    data["Rider"] = data["RIDER_TYPE"].str.title()
    data["Weather"] = data["WEATHER_CONDITION"]
    data["Hour"] = data["HOUR_LOCAL"].dt.hour
    rush = data.loc[data["IS_EVENING_RUSH"]]
    evening = rush.groupby(["Rider", "Weather"]).agg(
        mean_rides=("RIDE_COUNT", "mean"), hours=("HOUR_LOCAL", "nunique")
    )
    means = evening["mean_rides"].unstack("Weather")
    profile = data.groupby(["Weather", "Rider", "Hour"]).agg(
        mean_rides=("RIDE_COUNT", "mean"), hours=("HOUR_LOCAL", "nunique")
    )
    return Comparison(evening, profile, 100 * (means["Wet"] / means["Dry"] - 1),
                      rush.groupby("Weather")["HOUR_LOCAL"].nunique())


def styled_chart():
    figure = go.Figure()
    figure.update_layout(
        template="none", height=335, margin=dict(l=56, r=15, t=40, b=52),
        paper_bgcolor="white", plot_bgcolor="white", hoverlabel=dict(bgcolor="white"),
        font=dict(family="Inter, Arial, sans-serif", size=13, color="#2b3833"),
        legend=dict(orientation="h", yanchor="bottom", y=1.04, x=0, xanchor="left"),
        yaxis=dict(title="Average trips per hour", rangemode="tozero", tickformat=",d",
                   gridcolor="#e0e5e2", zerolinecolor="#c9d3cc", fixedrange=True),
        xaxis=dict(fixedrange=True),
    )
    return figure


def evening_chart(data):
    figure = styled_chart()
    for weather, color in WEATHER.items():
        values = data.evening.xs(weather, level="Weather").reindex(RIDERS)
        figure.add_bar(
            name=weather, x=values.index.tolist(), y=values.mean_rides.tolist(),
            customdata=values.hours.tolist(), marker_color=color,
            text=[f"{n:,.0f}" for n in values.mean_rides], textposition="outside", cliponaxis=False,
            hovertemplate=("%{x} · " + weather + "<br>%{y:,.1f} trips/hour"
                           "<br>%{customdata} observed hours<extra></extra>"),
        )
    figure.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08)
    figure.update_yaxes(range=[0, 1.15 * data.evening["mean_rides"].max()])
    return figure


def profile_chart(data, selection="Dry", *, include_weather_toggle=False):
    figure = styled_chart()
    conditions = WEATHER.keys() if include_weather_toggle else [selection]
    for weather in conditions:
        for rider, color in RIDERS.items():
            values = data.profile.xs((weather, rider), level=("Weather", "Rider")).reindex(range(24))
            figure.add_scatter(
                name=rider, x=list(range(24)), y=values.mean_rides.tolist(),
                customdata=list(zip([f"{h:02d}:00" for h in range(24)], values.hours.tolist())),
                mode="lines+markers", marker=dict(size=6, color=color),
                line=dict(color=color, width=2.8, dash="solid" if rider == "Member" else "dash"),
                visible=weather == selection, connectgaps=False,
                hovertemplate=(rider + " · " + weather + " · %{customdata[0]}"
                               "<br>%{y:,.1f} trips/hour<br>%{customdata[1]} observed hours<extra></extra>"),
            )
    ticks = [0, 4, 8, 12, 16, 20, 23]
    figure.update_xaxes(title="Hour of day in Chicago", range=[-0.3, 23.3], tickvals=ticks,
                        ticktext=[f"{h:02d}:00" for h in ticks], showgrid=False, zeroline=False)
    figure.update_yaxes(range=[0, 1.08 * data.profile["mean_rides"].max()])
    return figure


def change_text(data):
    return " · ".join(f"{rider} {data.wet_change[rider]:+.1f}%" for rider in ["Casual", "Member"])


def sample_text(data):
    return f"Based on {data.hours['Wet']:,} wet hours and {data.hours['Dry']:,} dry hours in the quarter."


METHOD = (
    "Counts include zero-trip hours. Wet hours have positive or trace precipitation at Chicago "
    "Midway airport. Dry hours have a measured zero. Hours with missing weather are excluded. "
    "Rain may differ elsewhere in Chicago. The comparison describes an association over this quarter."
)
SOURCE_LINKS = [
    ("Divvy System Data", "https://divvybikes.com/system-data"),
    ("Iowa Environmental Mesonet", "https://mesonet.agron.iastate.edu/request/hourlyprecip.phtml"),
]
PLOT_CONFIG = {"displayModeBar": False, "responsive": True}
