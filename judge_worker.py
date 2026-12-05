import logging
import os
from time import sleep
from uuid import uuid4

import psycopg
from anthropic import APIError

from db import get_connection
from judge import evaluate_answer


def process_next_review(evaluate=evaluate_answer):
    claim_id = uuid4()
    with get_connection() as connection:
        job = connection.execute(
            """
            WITH next_job AS (
                SELECT j.request_id
                FROM judge_reviews AS j
                JOIN chat_requests AS r USING (request_id)
                WHERE j.status = 'pending'
                  AND (j.claimed_until IS NULL OR j.claimed_until < now())
                ORDER BY r.created_at
                LIMIT 1
                FOR UPDATE OF j SKIP LOCKED
            )
            UPDATE judge_reviews AS j
            SET claim_id = %s, claimed_until = now() + interval '5 minutes'
            FROM next_job AS n, chat_requests AS r
            WHERE j.request_id = n.request_id AND r.request_id = n.request_id
            RETURNING j.request_id, r.question, r.answer, j.grounding_context
            """,
            (claim_id,),
        ).fetchone()
    if job is None:
        return False

    request_id, question, answer, context = job
    try:
        result = evaluate(question, answer, context)
    except (APIError, ValueError) as error:
        # Keep provider request details out of the stored error.
        logging.warning("Judge failed for %s (%s)", request_id, type(error).__name__)
        with get_connection() as connection:
            connection.execute(
                """
                UPDATE judge_reviews
                SET status = 'failed', error = %s, completed_at = now(),
                    claim_id = NULL, claimed_until = NULL
                WHERE request_id = %s AND claim_id = %s
                """,
                (type(error).__name__, request_id, claim_id),
            )
    else:
        with get_connection() as connection:
            connection.execute(
                """
                UPDATE judge_reviews
                SET status = 'completed', verdict = %s, explanation = %s, model = %s,
                    input_tokens = %s, output_tokens = %s, cost_usd = %s,
                    completed_at = now(), claim_id = NULL, claimed_until = NULL
                WHERE request_id = %s AND claim_id = %s
                """,
                (result.verdict, result.explanation, result.model, result.input_tokens,
                 result.output_tokens, result.cost_usd, request_id, claim_id),
            )
    return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if os.getenv("ENABLE_JUDGE", "0") != "1" or os.getenv("APP_MODE", "demo") != "live":
        logging.info("Judge disabled.")
        raise SystemExit(0)
    if not os.getenv("ANTHROPIC_API_KEY"):
        logging.error("Set ANTHROPIC_API_KEY to run the judge in live mode.")
        raise SystemExit(0)
    logging.info("Judge worker ready.")
    while True:
        try:
            if process_next_review():
                continue
        except psycopg.Error as error:
            logging.warning("Database operation failed (%s)", type(error).__name__)
        sleep(3)
