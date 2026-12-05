CREATE TABLE IF NOT EXISTS chat_requests (
    request_id UUID PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    mode TEXT NOT NULL CHECK (mode IN ('demo', 'live')),
    response_time_s DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_calls (
    request_id UUID NOT NULL REFERENCES chat_requests(request_id),
    call_number INTEGER NOT NULL,
    model TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    response_time_s DOUBLE PRECISION NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd NUMERIC(12, 6) NOT NULL,
    PRIMARY KEY (request_id, call_number)
);

ALTER TABLE chat_requests
    ADD COLUMN IF NOT EXISTS question TEXT,
    ADD COLUMN IF NOT EXISTS answer TEXT,
    ADD COLUMN IF NOT EXISTS is_synthetic BOOLEAN NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS user_feedback (
    request_id UUID PRIMARY KEY REFERENCES chat_requests(request_id),
    score SMALLINT NOT NULL CHECK (score IN (-1, 1)),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS judge_reviews (
    request_id UUID PRIMARY KEY REFERENCES chat_requests(request_id),
    grounding_context JSONB,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'failed')),
    claim_id UUID,
    claimed_until TIMESTAMPTZ,
    verdict TEXT CHECK (verdict IN ('supported', 'partly_supported', 'unsupported', 'appropriate_abstention')),
    explanation TEXT,
    error TEXT,
    model TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost_usd NUMERIC(12, 6),
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS judge_reviews_pending ON judge_reviews (claimed_until)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS beta_request_slots (
    request_id UUID PRIMARY KEY,
    reserved_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS beta_request_slots_time ON beta_request_slots (reserved_at);

CREATE OR REPLACE VIEW monitoring_requests AS
SELECT r.request_id, r.created_at, r.mode, r.response_time_s, r.is_synthetic,
       f.score, j.status AS judge_status, j.verdict, j.cost_usd AS judge_cost_usd,
       COUNT(c.call_number) AS claude_calls,
       COALESCE(SUM(c.input_tokens), 0) AS input_tokens,
       COALESCE(SUM(c.output_tokens), 0) AS output_tokens,
       COALESCE(SUM(c.cost_usd), 0) AS answer_cost_usd
FROM chat_requests AS r
LEFT JOIN user_feedback AS f USING (request_id)
LEFT JOIN judge_reviews AS j USING (request_id)
LEFT JOIN llm_calls AS c USING (request_id)
GROUP BY r.request_id, f.score, j.status, j.verdict, j.cost_usd;
