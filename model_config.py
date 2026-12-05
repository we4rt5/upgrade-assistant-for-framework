import os


BASELINE_MODEL = "claude-haiku-4-5"
CANDIDATE_MODEL = "claude-haiku-5-5"
ANSWER_MODELS = (BASELINE_MODEL, CANDIDATE_MODEL)


def answer_model():
    model = os.getenv("CLAUDE_ANSWER_MODEL", BASELINE_MODEL)
    if model not in ANSWER_MODELS:
        raise ValueError(f"Unknown CLAUDE_ANSWER_MODEL: {model}")
    return model


def estimate_cost(model, input_tokens, output_tokens):
    input_rate, output_rate = 1.0, 5.0
    if model == CANDIDATE_MODEL:
        input_rate, output_rate = (0.10, 0.50) if input_tokens <= 100_000 else (0.50, 2.50)
    return (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000
