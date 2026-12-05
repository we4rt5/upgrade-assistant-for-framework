from dataclasses import dataclass
from datetime import datetime


@dataclass
class LLMCallRecord:
    call_number: int
    model: str
    started_at: datetime
    response_time_s: float
    input_tokens: int
    output_tokens: int
    cost_usd: float

    