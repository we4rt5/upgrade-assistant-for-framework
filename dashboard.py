import os

import pandas as pd
import psycopg
import streamlit as st

from db_query import get_monitoring_stats, list_monitoring_requests


st.set_page_config(page_title="Framework Assistant Monitoring", layout="wide")
st.title("Framework Assistant Monitoring")
dataset = st.selectbox(
    "Dataset", ["Live chat", "Demo chat", "Synthetic data"],
    index=0 if os.getenv("APP_MODE") == "live" else 1,
)
scope = {"Live chat": "live", "Demo chat": "demo", "Synthetic data": "synthetic"}[dataset]

try:
    stats = get_monitoring_stats(scope)
    rows = list_monitoring_requests(scope)
except psycopg.Error:
    st.error("Could not load monitoring data. Check the PostgreSQL connection and schema.")
    st.stop()

total, average_time, answer_cost, judge_cost, up, down, pending, failed = stats
columns = st.columns(4)
columns[0].metric("Requests", total)
columns[1].metric("Average response time", f"{average_time:.3f} s" if average_time is not None else "—")
columns[2].metric("Answer cost", f"${answer_cost:.6f}")
columns[3].metric("Judge cost", f"${judge_cost:.6f}")

columns = st.columns(4)
columns[0].metric("Thumbs up", up)
columns[1].metric("Thumbs down", down)
columns[2].metric("Judge pending", pending)
columns[3].metric("Judge failed", failed)

if not rows:
    st.info("No requests in this dataset yet.")
    st.stop()

data = pd.DataFrame(rows)
st.subheader("Response time")
st.line_chart(data.sort_values("created_at"), x="created_at", y="response_time_s")

verdicts = data["verdict"].value_counts()
if not verdicts.empty:
    st.subheader("Judge verdicts in the latest requests")
    st.bar_chart(verdicts.rename("requests"))

st.subheader("Latest requests")
st.dataframe(
    data[["created_at", "question", "response_time_s", "claude_calls", "input_tokens",
          "output_tokens", "score", "judge_status", "verdict"]],
    hide_index=True,
)

review = st.selectbox("Inspect a response", rows, index=None, format_func=lambda row: (
    f"{row['created_at']:%Y-%m-%d %H:%M:%S} · "
    f"{(row['question'] or 'Question unavailable')[:100]}"
))
if review is not None:
    st.text("Question")
    st.text(review["question"] or "Unavailable")
    st.text("Answer")
    st.text(review["answer"] or "Unavailable")
    if review["explanation"]:
        st.text("Judge explanation")
        st.text(review["explanation"])
    if review["judge_error"]:
        st.warning(f"Judge failed: {review['judge_error']}")
