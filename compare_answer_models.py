import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import median
from threading import Lock
from time import perf_counter

from anthropic import APIError
from requests import RequestException

from compatibility import MODEL_QUESTION, PART_QUESTION, PROCESSOR_QUESTIONS
from evaluate_rag import DEFAULT_JUDGE, JUDGE_INSTRUCTIONS, judge_answer, load_cases
from model_config import ANSWER_MODELS, BASELINE_MODEL


CASES = Path(__file__).with_name("evaluation") / "beta-qa.json"
GUARD_QUESTIONS = {"model": MODEL_QUESTION, "part": PART_QUESTION, **PROCESSOR_QUESTIONS}


def compare_case(case, model):
    import rag_helper

    history = []
    calls = []
    row = {"id": case["id"], "model": model}
    question = case["question"]
    try:
        if previous_question := case.get("previous_question"):
            rag_helper.rag(previous_question, history=history, call_records=calls, model=model)
        started = perf_counter()
        answer = rag_helper.rag(question, history=history, call_records=calls, model=model)
        row.update(
            answer=answer,
            answer_seconds=perf_counter() - started,
            answer_cost_usd=sum(call.cost_usd for call in calls),
            model_calls=len(calls),
        )
        if guard := case.get("expected_guard"):
            row["passed"] = answer == GUARD_QUESTIONS[guard] and not calls
        else:
            graded_case = {**case, "question": f"{previous_question}\nUser clarification: {question}"} if previous_question else case
            row.update(judge_answer(rag_helper.client, DEFAULT_JUDGE, graded_case, answer))
    except (APIError, RequestException, RuntimeError, ValueError) as error:
        row["error"] = type(error).__name__
        if isinstance(error, APIError):
            row["status_code"] = getattr(error, "status_code", None)
    if "answer_cost_usd" not in row:
        row["answer_cost_usd"] = sum(call.cost_usd for call in calls)
        row["model_calls"] = len(calls)
    return row


def main():
    parser = argparse.ArgumentParser(description="Compare answer models on the beta evaluation set.")
    parser.add_argument("--workers", type=int, default=3, choices=range(1, 5))
    args = parser.parse_args()
    import rag_helper

    cases = load_cases(CASES)
    fingerprint = hashlib.sha256()
    for path in (CASES, *(CASES.parent.parent / name for name in (
        "rag_helper.py", "compatibility.py", "model_config.py", "documents.json",
    ))):
        fingerprint.update(path.read_bytes())
    fingerprint.update((DEFAULT_JUDGE + JUDGE_INSTRUCTIONS).encode())
    path = Path(".evaluation-runs") / f"beta-model-comparison-{fingerprint.hexdigest()[:12]}.jsonl"
    path.parent.mkdir(exist_ok=True)
    rows = {}
    if path.exists():
        for line in path.read_text().splitlines():
            row = json.loads(line)
            rows[row["id"], row["model"]] = row

    encode = rag_helper.encoder.encode
    lock = Lock()

    def locked_encode(*args, **kwargs):
        with lock:
            return encode(*args, **kwargs)

    rag_helper.encoder.encode = locked_encode
    try:
        with path.open("a", encoding="utf-8") as output, ThreadPoolExecutor(max_workers=args.workers) as executor:
            pending = [
                (case, model)
                for case in cases
                for model in ((BASELINE_MODEL,) if case.get("expected_guard") else ANSWER_MODELS)
                if "passed" not in rows.get((case["id"], model), {})
            ]
            for offset in range(0, len(pending), args.workers):
                batch = pending[offset:offset + args.workers]
                jobs = [executor.submit(compare_case, case, model) for case, model in batch]
                for job in as_completed(jobs):
                    row = job.result()
                    rows[row["id"], row["model"]] = row
                    print(row["id"], row["model"], row.get("passed", row.get("error")), flush=True)
                    output.write(json.dumps(row, ensure_ascii=False) + "\n")
                    output.flush()
                if any(rows[c["id"], m].get("status_code") in {400, 401, 403, 404, 429} for c, m in batch):
                    break
    finally:
        rag_helper.encoder.encode = encode

    print(path.resolve())
    expected_count = sum(1 if case.get("expected_guard") else len(ANSWER_MODELS) for case in cases)
    if len(rows) != expected_count or any("passed" not in row for row in rows.values()):
        raise SystemExit("Comparison is incomplete. Rerunning will reuse completed rows.")

    guards = {case["id"] for case in cases if case.get("expected_guard")}
    print(f"Clarifications without an API call: {sum(rows[id, BASELINE_MODEL]['passed'] for id in guards)}/{len(guards)}")
    for model in ANSWER_MODELS:
        scored = [row for (case_id, used), row in rows.items() if case_id not in guards and used == model]
        passed = sum(row["passed"] for row in scored)
        cost = sum(row["answer_cost_usd"] for row in scored)
        elapsed = median(row["answer_seconds"] for row in scored)
        print(f"{model}: {passed}/{len(scored)} passed, ${cost:.4f} answer cost, {elapsed:.2f} s median")


if __name__ == "__main__":
    main()
