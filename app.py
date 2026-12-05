import os
from hashlib import sha256
from hmac import compare_digest
from time import perf_counter

import psycopg
import streamlit as st

from db import reserve_beta_request, save_feedback, save_request

DEMO_MODE = os.getenv("APP_MODE", "demo") != "live"
BETA_MODE = os.getenv("BETA_MODE", "0") == "1"
STORE_CHAT_TEXT = not BETA_MODE or os.getenv("BETA_STORE_CHAT_TEXT", "0") == "1"
ENABLE_JUDGE = not DEMO_MODE and STORE_CHAT_TEXT and os.getenv("ENABLE_JUDGE", "0") == "1"

st.title('Framework Upgrade Assistant')

if BETA_MODE:
    access_code = os.getenv("BETA_ACCESS_CODE", "")
    if not access_code:
        st.error("Beta access is unavailable.")
        st.stop()
    fingerprint = sha256(access_code.encode()).hexdigest()
    if st.session_state.get("beta_access_grant") != fingerprint:
        with st.form("beta_access", clear_on_submit=True):
            entered_code = st.text_input("Invite code", type="password")
            submitted = st.form_submit_button("Open chat")
        if submitted and compare_digest(entered_code.encode(), access_code.encode()):
            st.session_state["beta_access_grant"] = fingerprint
            st.rerun()
        if submitted:
            st.error("The invite code is incorrect.")
        st.stop()
    if STORE_CHAT_TEXT:
        st.caption("Questions and responses are saved for beta evaluation.")

if 'messages' not in st.session_state:
    st.session_state.messages = []

history = st.session_state.messages
if "request_ids" not in st.session_state:
    st.session_state.request_ids = {}

request_ids = st.session_state.request_ids

def store_feedback(request_id, widget_key):
    selected = st.session_state[widget_key]
    score = None if selected is None else (1 if selected == 1 else -1)
    status_key = f"feedback_status_{request_id}"

    try:
        save_feedback(request_id, score)
    except psycopg.Error:
        st.session_state[status_key] = ("error", "Your feedback could not be saved.")
    else:
        message = {
            1: "👍 Feedback saved.",
            -1: "👎 Feedback saved.",
            None: "Feedback removed.",
        }[score]
        st.session_state[status_key] = ("saved", message)


def show_feedback(request_id):
    widget_key = f"feedback_{request_id}"
    st.feedback(
        "thumbs",
        key=widget_key,
        on_change=store_feedback,
        args=(request_id, widget_key),
    )
    status = st.session_state.get(f"feedback_status_{request_id}")
    if status is not None:
        kind, message = status
        if kind == "error":
            st.warning(message)
        else:
            st.caption(message)


for index, message in enumerate(history):
    with st.chat_message(message['role']):
        st.write(message['content'])

        request_id = request_ids.get(index)
        if request_id is not None:
            show_feedback(request_id)

question = st.chat_input('Ask about your Framework laptop', max_chars=1500 if BETA_MODE else None)

if question:
    if BETA_MODE and len(question) > 1500:
        st.warning("Use 1,500 characters or fewer.")
        st.stop()

    with st.chat_message("user"):
        st.write(question)

    with st.chat_message("assistant"):
        call_records = []
        judge_context = {} if ENABLE_JUDGE else None
        timer = perf_counter()
        if DEMO_MODE:
            answer = f"Demo mode. You asked: {question}"
            history.extend([
                {"role": "user", "content": question},
                {"role": "assistant", "content": answer},
            ])
        else:
            from anthropic import APIError
            from requests import RequestException

            if not os.getenv("ANTHROPIC_API_KEY"):
                st.error("Set ANTHROPIC_API_KEY to use live mode.")
                st.stop()

            if BETA_MODE:
                try:
                    accepted = reserve_beta_request(
                        per_minute=int(os.getenv("BETA_REQUESTS_PER_MINUTE", "5")),
                        per_day=int(os.getenv("BETA_REQUESTS_PER_DAY", "40")),
                    )
                except (psycopg.Error, ValueError):
                    st.error("Beta requests are temporarily unavailable.")
                    st.stop()
                if not accepted:
                    st.warning("The beta request limit has been reached. Try again later.")
                    st.stop()

            try:
                from rag_helper import rag

                with st.spinner("Looking up Framework documentation..."):
                    answer = rag(
                        question, history=history, call_records=call_records,
                        judge_context=judge_context,
                    )
            except (APIError, RequestException, RuntimeError, OSError, ValueError):
                st.error("The assistant could not complete this request. Try again.")
                st.stop()

        st.write(answer)


        elapsed = perf_counter() - timer
        try:
            request_id = save_request(
                elapsed,
                call_records,
                mode="demo" if DEMO_MODE else "live",
                question=question if STORE_CHAT_TEXT else None,
                answer=answer if STORE_CHAT_TEXT else None,
                judge_context=judge_context,
            )
        except psycopg.Error:
            st.warning("The answer was shown, but it could not be saved.")
        else:
            request_ids[len(history) - 1] = request_id
            show_feedback(request_id)

        st.caption(f"Response time: {elapsed:.3f} s")

        if call_records:
            total_in = sum(record.input_tokens for record in call_records)
            total_out = sum(record.output_tokens for record in call_records)
            total_cost = sum(record.cost_usd for record in call_records)

            st.caption(
                f"Claude calls: {len(call_records)} · "
                f"Input: {total_in} · Output: {total_out} · "
                f"Estimated cost: \\${total_cost:.6f}"
            )
