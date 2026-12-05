import argparse
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from random import Random
from uuid import NAMESPACE_URL, uuid5

from db import get_connection


SCENARIOS = (
    (
        "Which guide covers replacing the Framework Laptop 13 display?",
        "See the official Display Replacement Guide for your configuration.",
        "supported", "The response identifies the guide and preserves its scope.",
    ),
    (
        "Will this memory fit my Framework laptop?",
        "Which Framework laptop model and processor generation do you have?",
        "appropriate_abstention", "The model and generation affect compatibility.",
    ),
    (
        "Which kit do I need, and which parts can I keep?",
        "Check the Bottom Cover Upgrade Kit.",
        "partly_supported", "The proposed kit is addressed, but reusable parts are omitted.",
    ),
    (
        "Which firmware update does my Laptop 16 need?",
        "Download any BIOS update for the Framework Laptop 13.",
        "unsupported", "The answer recommends firmware for the wrong model.",
    ),
)


def seed_monitoring(count, seed):
    random = Random(seed)
    now = datetime.now(UTC)
    inserted = 0

    with get_connection() as connection:
        for index in range(count):
            request_id = uuid5(NAMESPACE_URL, f"framework-monitoring-synthetic/{seed}/{index}")
            question, answer, verdict, explanation = random.choices(SCENARIOS, weights=(6, 2, 2, 1))[0]
            elapsed = round(random.uniform(0.7, 9.0), 3)
            created_at = now - timedelta(minutes=random.randrange(7 * 24 * 60))
            score = random.choice([None, 1, 1, 1, -1] if verdict == "supported" else [None, -1, -1, 1])
            input_tokens, output_tokens = random.randint(500, 3000), random.randint(60, 250)
            saved = connection.execute(
                """
                INSERT INTO chat_requests (request_id, created_at, mode, response_time_s, question, answer, is_synthetic)
                VALUES (%s, %s, 'demo', %s, %s, %s, true)
                ON CONFLICT DO NOTHING
                RETURNING request_id
                """,
                (request_id, created_at, elapsed, question, answer),
            ).fetchone()
            if saved is None:
                continue

            cost = Decimal(input_tokens + 5 * output_tokens) / 1_000_000
            connection.execute(
                """
                INSERT INTO llm_calls (request_id, call_number, model, started_at, response_time_s,
                                       input_tokens, output_tokens, cost_usd)
                VALUES (%s, 1, 'synthetic', %s, %s, %s, %s, %s)
                """,
                (request_id, created_at, elapsed, input_tokens, output_tokens, cost),
            )
            connection.execute(
                """
                INSERT INTO judge_reviews (request_id, status, verdict, explanation, model, input_tokens,
                                           output_tokens, cost_usd, completed_at)
                VALUES (%s, 'completed', %s, %s, 'synthetic', %s, 50, %s, %s)
                """,
                (request_id, verdict, explanation, input_tokens, Decimal(input_tokens + 250) / 1_000_000, created_at),
            )
            if score is not None:
                connection.execute(
                    "INSERT INTO user_feedback (request_id, score, updated_at) VALUES (%s, %s, %s)",
                    (request_id, score, created_at),
                )
            inserted += 1
    return inserted


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed labeled synthetic monitoring data without API calls.")
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be positive")
    print(f"Inserted {seed_monitoring(args.count, args.seed)} synthetic requests.")
