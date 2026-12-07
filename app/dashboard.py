"""Streamlit entry point for the Chicago Divvy dashboard."""

from pathlib import Path
import sys

import streamlit as st

# Streamlit's test runner can run the script without adding its directory.
app_directory = str(Path(__file__).resolve().parent)
if app_directory not in sys.path:
    sys.path.insert(0, app_directory)
from charts import (METHOD, PLOT_CONFIG, SOURCE_LINKS, WEATHER, change_text, evening_chart,
                    load_comparison, profile_chart, sample_text)


st.set_page_config(page_title="Divvy ridership in the rain", page_icon="🚲", layout="wide")
st.title("Divvy ridership in the rain")
st.caption("Chicago · July–September 2025 · Weekday trip starts")

try:
    data = load_comparison()
except FileNotFoundError:
    st.error("Run the project pipeline to create the hourly_rides.csv Snowflake export.")
    st.stop()

left, right = st.columns([1, 1.2], gap="large")
with left:
    st.subheader("Evening rush")
    st.write("Average trips per hour from 5 to 7 p.m.")
    st.plotly_chart(evening_chart(data), config=PLOT_CONFIG, use_container_width=True, theme=None)
    st.markdown(f"**Wet vs. dry** · {change_text(data)}")
    st.caption(sample_text(data))
with right:
    st.subheader("Weekday profile")
    weather = st.radio("Weather for the hourly profile", list(WEATHER), horizontal=True)
    st.plotly_chart(profile_chart(data, weather), config=PLOT_CONFIG, use_container_width=True, theme=None)
    st.caption("Each point averages trips starting in that hour. Hover to see its sample size.")

with st.expander("Data and definitions"):
    st.write(METHOD)
    st.markdown(" · ".join(f"[{label}]({url})" for label, url in SOURCE_LINKS))
