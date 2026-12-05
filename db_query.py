from psycopg.rows import dict_row

from db import get_connection


def list_recent_requests(limit=5):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT created_at, mode, response_time_s
            FROM chat_requests
            WHERE NOT is_synthetic
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (limit,),
        ).fetchall()

def get_stats():
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT
                COUNT(*),
                AVG(response_time_s),
                COALESCE(SUM(answer_cost_usd), 0)
            FROM monitoring_requests
            WHERE NOT is_synthetic
            """
        ).fetchone()

def get_monitoring_stats(scope):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT COUNT(*), AVG(response_time_s),
                   COALESCE(SUM(answer_cost_usd), 0), COALESCE(SUM(judge_cost_usd), 0),
                   COUNT(*) FILTER (WHERE score = 1), COUNT(*) FILTER (WHERE score = -1),
                   COUNT(*) FILTER (WHERE judge_status = 'pending'), COUNT(*) FILTER (WHERE judge_status = 'failed')
            FROM monitoring_requests
            WHERE CASE WHEN is_synthetic THEN 'synthetic' ELSE mode END = %s
            """,
            (scope,),
        ).fetchone()


def list_monitoring_requests(scope, limit=100):
    with get_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT m.*, r.question, r.answer, j.explanation, j.error AS judge_error
            FROM monitoring_requests AS m
            JOIN chat_requests AS r USING (request_id)
            LEFT JOIN judge_reviews AS j USING (request_id)
            WHERE CASE WHEN m.is_synthetic THEN 'synthetic' ELSE m.mode END = %s
            ORDER BY m.created_at DESC
            LIMIT %s
            """,
            (scope, limit),
        )
        return cursor.fetchall()


if __name__ == "__main__":
    for created_at, mode, elapsed in list_recent_requests():
        print(f"{created_at}  {mode}  {elapsed:.3f} s")
