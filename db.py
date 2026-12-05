import os
from uuid import uuid4
import psycopg
from dotenv import load_dotenv
from psycopg.types.json import Jsonb

load_dotenv()

def get_connection():
    return psycopg.connect(
        host=os.getenv("PGHOST", "127.0.0.1"),
        port=os.getenv("PGPORT", "5433"),
        dbname="framework",
        user="framework",
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=3,
    )


def reserve_beta_request(*, per_minute, per_day):
    with get_connection() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(81022, 1)")
        recent, today = connection.execute(
            """
            SELECT COUNT(*) FILTER (WHERE reserved_at >= clock_timestamp() - interval '1 minute'),
                   COUNT(*)
            FROM beta_request_slots
            WHERE reserved_at >= clock_timestamp() - interval '24 hours'
            """
        ).fetchone()
        if recent >= per_minute or today >= per_day:
            return False
        connection.execute(
            "DELETE FROM beta_request_slots WHERE reserved_at < clock_timestamp() - interval '24 hours'"
        )
        connection.execute("INSERT INTO beta_request_slots (request_id) VALUES (%s)", (uuid4(),))
    return True


def save_request(elapsed, call_records, *, mode, question=None, answer=None, judge_context=None):
    request_id = uuid4()

    with get_connection() as connection:
        connection.execute(""" INSERT INTO chat_requests ( request_id, response_time_s, mode, question, answer)
            VALUES (%s, %s, %s, %s, %s) """, (request_id, elapsed, mode, question, answer),)

        for record in call_records:
            connection.execute(
                """
                INSERT INTO llm_calls (
                    request_id, call_number, model, started_at,
                    response_time_s, input_tokens, output_tokens, cost_usd
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    request_id,
                    record.call_number,
                    record.model,
                    record.started_at,
                    record.response_time_s,
                    record.input_tokens,
                    record.output_tokens,
                    record.cost_usd,
                ),
            )

        if judge_context is not None:
            connection.execute(
                "INSERT INTO judge_reviews (request_id, grounding_context) VALUES (%s, %s)",
                (request_id, Jsonb(judge_context)),
            )

    return request_id
def save_feedback(request_id, score):
    with get_connection() as connection:
        if score is None:
            connection.execute(
                "DELETE FROM user_feedback WHERE request_id = %s",
                (request_id,),
            )
            return

        connection.execute(
            """
            INSERT INTO user_feedback (request_id, score)
            VALUES (%s, %s)
            ON CONFLICT (request_id) DO UPDATE
            SET score = EXCLUDED.score, updated_at = now()
            """,
            (request_id, score),
        )
