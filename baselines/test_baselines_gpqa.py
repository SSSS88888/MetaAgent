import argparse
import json
import os
import random
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from tqdm import tqdm

_ROOT = Path(__file__).resolve().parent.parent
_BASELINES_DIR = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
if str(_BASELINES_DIR) not in sys.path:
    sys.path.insert(0, str(_BASELINES_DIR))

from baseclass.LLM import get_token_ledger, reset_token_ledger

import baselines as baseline_methods

direct = baseline_methods.direct
COT = baseline_methods.COT
COT_SC = baseline_methods.COT_SC
llm_debate = baseline_methods.llm_debate
self_refine = baseline_methods.self_refine
spp = baseline_methods.spp

_DEFAULT_DATA = Path(__file__).resolve().parent / "gpqa_data" / "dataset" / "gpqa_diamond.csv"

METHODS = {
    "direct": direct,
    "cot": COT,
    "cot_sc": COT_SC,
    "llm_debate": llm_debate,
    "self_refine": self_refine,
    "spp": spp,
}

_checkpoint_lock = threading.Lock()


def _empty_token_ledger():
    return {
        "total_tokens": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "api_calls": 0,
    }


def _merge_token_ledgers(target, source):
    for key in _empty_token_ledger():
        target[key] += source.get(key, 0)


def _format_token_bill(tokens):
    return (
        f"calls={tokens['api_calls']:,} | "
        f"prompt={tokens['prompt_tokens']:,} | "
        f"completion={tokens['completion_tokens']:,} | "
        f"total={tokens['total_tokens']:,}"
    )


def _record_id(row, fallback_index):
    if "Record ID" in row and pd.notna(row["Record ID"]):
        return str(row["Record ID"])
    return f"row-{fallback_index}"


def create_prompt(question, correct_answer, wrong_answers, record_id):
    all_answers = wrong_answers.copy()
    all_answers.append(correct_answer)
    rng = random.Random(str(record_id))
    rng.shuffle(all_answers)
    correct_position = all_answers.index(correct_answer)

    prompt = f"{question}\n"
    options = ["(a)", "(b)", "(c)", "(d)"]
    for idx, answer in enumerate(all_answers):
        prompt += f"{options[idx]} {answer}\n"

    prompt += (
        "\nFollow the answer format: <|submit|> <fill in the answer's label>, "
        "for example: <|submit|> (a)"
    )
    return prompt, options[correct_position]


def _is_valid_result(result, retry_empty):
    if not result:
        return False
    answer = (result.get("model_answer") or "").strip()
    if not answer:
        return not retry_empty
    return True


def load_checkpoint(checkpoint_path):
    """method -> record_id -> result"""
    store = {}
    path = Path(checkpoint_path)
    if not path.exists() or path.stat().st_size == 0:
        return store

    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("==="):
                continue
            try:
                result = json.loads(line)
            except json.JSONDecodeError:
                continue
            method = result.get("method")
            record_id = result.get("record_id")
            if not method or not record_id:
                continue
            store.setdefault(method, {})[record_id] = result
    return store


def append_checkpoint(checkpoint_path, result):
    with _checkpoint_lock:
        with open(checkpoint_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(result, ensure_ascii=False) + "\n")


def process_row(row, row_index, method_name):
    question = row["Question"]
    correct_answer = row["Correct Answer"]
    wrong_answers = [
        row["Incorrect Answer 1"],
        row["Incorrect Answer 2"],
        row["Incorrect Answer 3"],
    ]
    record_id = _record_id(row, row_index)

    prompt, correct_label = create_prompt(
        question, correct_answer, wrong_answers, record_id
    )
    method_fn = METHODS[method_name]

    reset_token_ledger()
    try:
        model_answer = method_fn(prompt)
    except Exception:
        traceback.print_exc()
        model_answer = ""
    tokens = get_token_ledger()

    is_correct = False
    if model_answer and "<|submit|>" in model_answer:
        try:
            submitted_answer = model_answer.split("<|submit|>")[1].strip()
            is_correct = correct_label.lower() in submitted_answer.lower()
        except Exception:
            is_correct = False

    return {
        "method": method_name,
        "record_id": record_id,
        "question": question,
        "correct_label": correct_label,
        "correct_answer": correct_answer,
        "model_answer": model_answer,
        "is_correct": is_correct,
        "tokens": tokens,
    }


def _summarize_records(records):
    method_tokens = _empty_token_ledger()
    correct = 0
    for result in records:
        if result.get("is_correct"):
            correct += 1
        _merge_token_ledgers(method_tokens, result.get("tokens", {}))
    return correct, method_tokens


def evaluate_model(
    method_name,
    data_path,
    checkpoint_path,
    max_workers=4,
    limit=None,
    resume=True,
    retry_empty=True,
):
    df = pd.read_csv(data_path)
    if limit is not None:
        df = df.head(limit)

    checkpoint = load_checkpoint(checkpoint_path) if resume else {}
    existing = checkpoint.get(method_name, {})
    total = len(df)

    pending = []
    for index, row in df.iterrows():
        record_id = _record_id(row, index)
        cached = existing.get(record_id)
        if resume and _is_valid_result(cached, retry_empty):
            continue
        pending.append((index, row))

    skipped = total - len(pending)
    if skipped:
        print(f"{method_name}: resume skip {skipped}/{total} completed questions")

    new_results = []
    session_tokens = _empty_token_ledger()

    if pending:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(process_row, row, index, method_name): index
                for index, row in pending
            }

            with tqdm(
                total=len(pending),
                desc=f"Evaluating {method_name}",
                initial=0,
            ) as pbar:
                for future in as_completed(futures):
                    index = futures[future]
                    try:
                        result = future.result()
                        append_checkpoint(checkpoint_path, result)
                        existing[result["record_id"]] = result
                        new_results.append(result)
                        _merge_token_ledgers(session_tokens, result.get("tokens", {}))
                    except Exception as e:
                        print(f"Error processing question {index} with {method_name}: {e}")
                    pbar.set_postfix(
                        new_tokens=session_tokens["total_tokens"],
                        done=len(existing),
                        refresh=False,
                    )
                    pbar.update(1)
    else:
        print(f"{method_name}: nothing to run, all questions already completed")

    records = [existing[_record_id(row, index)] for index, row in df.iterrows() if _record_id(row, index) in existing]
    # Preserve dataset order
    ordered = []
    for index, row in df.iterrows():
        record_id = _record_id(row, index)
        if record_id in existing:
            ordered.append(existing[record_id])
    records = ordered

    correct, method_tokens = _summarize_records(records)
    answered = sum(1 for r in records if (r.get("model_answer") or "").strip())

    accuracy = correct / total if total > 0 else 0
    avg_tokens = method_tokens["total_tokens"] / total if total > 0 else 0
    print(
        f"{method_name} accuracy: {accuracy * 100:.2f}% ({correct}/{total}) | "
        f"answered: {answered}/{total}"
    )
    print(
        f"{method_name} tokens: {_format_token_bill(method_tokens)} | "
        f"avg/question={avg_tokens:.0f} | this-run={_format_token_bill(session_tokens)}"
    )

    return accuracy, records, method_tokens, session_tokens, answered


def write_summary(summary_path, bill_path, summary):
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    bill_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Evaluate GPQA baselines.")
    parser.add_argument(
        "--data",
        default=str(_DEFAULT_DATA),
        help="Path to gpqa_diamond.csv",
    )
    parser.add_argument(
        "--methods",
        nargs="+",
        default=["cot_sc", "llm_debate", "self_refine", "spp"],
        choices=list(METHODS.keys()),
        help="Baseline methods to evaluate",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=min(4, os.cpu_count() or 1),
        help="Parallel workers (API-bound; keep small)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Evaluate only the first N questions",
    )
    parser.add_argument(
        "--checkpoint",
        default=str(Path(__file__).resolve().parent / "gpqa_checkpoint.jsonl"),
        help="Incremental checkpoint file (append per question)",
    )
    parser.add_argument(
        "--log",
        default=str(Path(__file__).resolve().parent / "gpqa_baseline_results.jsonl"),
        help="Path to write final per-method snapshots",
    )
    parser.add_argument(
        "--bill",
        default=str(Path(__file__).resolve().parent / "gpqa_token_bill.json"),
        help="Path to save token usage bill",
    )
    parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Resume from checkpoint (default: on)",
    )
    parser.add_argument(
        "--retry-empty",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Re-run questions whose model_answer is empty (default: on)",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Ignore checkpoint and start from scratch",
    )
    args = parser.parse_args()

    if not Path(args.data).exists():
        raise FileNotFoundError(
            f"Dataset not found: {args.data}\n"
            "Extract baselines/gpqa_dataset.zip with password 'deserted-untie-orchid'."
        )

    checkpoint_path = Path(args.checkpoint)
    log_path = Path(args.log)
    bill_path = Path(args.bill)
    summary_path = log_path.with_suffix(".summary.json")

    resume = args.resume and not args.fresh
    if args.fresh:
        checkpoint_path.write_text("", encoding="utf-8")
        log_path.write_text("", encoding="utf-8")
        print("Fresh run: checkpoint cleared")
    elif resume and checkpoint_path.exists() and checkpoint_path.stat().st_size > 0:
        print(f"Resume enabled: {checkpoint_path}")

    dataset_size = len(pd.read_csv(args.data))
    evaluated_questions = args.limit if args.limit is not None else dataset_size

    results = {}
    token_bills = {}
    answered_counts = {}
    session_totals = {}
    grand_total = _empty_token_ledger()
    model_name = os.getenv("OPENAI_MODEL", "unknown")

    for method in args.methods:
        print(f"\nStarting evaluation of {method}...")
        accuracy, records, method_tokens, session_tokens, answered = evaluate_model(
            method,
            args.data,
            checkpoint_path,
            max_workers=args.workers,
            limit=args.limit,
            resume=resume,
            retry_empty=args.retry_empty,
        )
        results[method] = accuracy
        token_bills[method] = method_tokens
        answered_counts[method] = answered
        session_totals[method] = session_tokens
        _merge_token_ledgers(grand_total, method_tokens)

        with open(log_path, "a", encoding="utf-8") as f:
            f.write(
                f"\n=== {method}: {accuracy * 100:.2f}% | answered {answered}/{evaluated_questions} | "
                f"{_format_token_bill(method_tokens)} ===\n"
            )
            for item in records:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")

        price_per_m = os.getenv("TOKEN_PRICE_PER_MILLION")
        estimated_cost = None
        if price_per_m:
            try:
                estimated_cost = grand_total["total_tokens"] / 1_000_000 * float(price_per_m)
            except ValueError:
                estimated_cost = None

        summary = {
            "model": model_name,
            "questions": evaluated_questions,
            "accuracy": results,
            "answered": answered_counts,
            "tokens": token_bills,
            "session_tokens": session_totals,
            "grand_total": grand_total,
            "checkpoint": str(checkpoint_path),
        }
        if estimated_cost is not None:
            summary["estimated_cost"] = estimated_cost
            summary["token_price_per_million"] = float(price_per_m)

        write_summary(summary_path, bill_path, summary)

    print("\n=== Final Results ===")
    for method, accuracy in results.items():
        print(
            f"{method}: {accuracy * 100:.2f}% | "
            f"answered {answered_counts.get(method, 0)}/{evaluated_questions}"
        )

    print("\n=== Token Bill (cumulative) ===")
    for method, tokens in token_bills.items():
        print(f"{method}: {_format_token_bill(tokens)}")
        print(f"  this run: {_format_token_bill(session_totals[method])}")
    print(f"GRAND TOTAL: {_format_token_bill(grand_total)}")

    print(f"\nCheckpoint (incremental): {checkpoint_path}")
    print(f"Detailed logs: {log_path}")
    print(f"Summary: {summary_path}")
    print(f"Token bill: {bill_path}")


if __name__ == "__main__":
    main()
