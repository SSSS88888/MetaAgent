#!/usr/bin/env python3
"""Run ML-Benchmark tasks with a pre-built MAS configuration.

Examples:
  python scripts/run_mlbench.py --list
  python scripts/run_mlbench.py --tasks titanic
  python scripts/run_mlbench.py --tasks 04 05 --mas examples/mlbench/ml_round1.json
  python scripts/run_mlbench.py --tasks all
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autodesign.evaluate.general_test import run_mas_test
from examples.mlbench import prompts as bench_prompts

DATA_ROOT = ROOT / "data" / "ml_benchmark"
DEFAULT_MAS = ROOT / "examples/mlbench/ml_round1.json"
DEFAULT_OUTPUT = ROOT / "workspace/mlbench_results.jsonl"
DEFAULT_LOG_DIR = ROOT / "workspace/mlbench_logs"

IRIS_REQ = (
    "Run data analysis on the given Iris dataset, include a plot, "
    "train a classifier, and report accuracy on a held-out test split."
)
WINES_REQ = (
    "Run data analysis on the given Wine recognition dataset, include a plot, "
    "train a model to predict wine class with 20% as test set, and show test accuracy."
)
BREAST_CANCER_REQ = (
    "Run data analysis on the given Wisconsin Breast Cancer dataset, include a plot, "
    "train a model to predict targets with 20% as validation, and show validation accuracy."
)

TASKS = {
    "01_iris": {
        "aliases": ["01", "iris"],
        "folder": "01_iris",
        "metric": "accuracy",
        "requirement": IRIS_REQ,
        "mode": "single",
    },
    "02_wines_recognition": {
        "aliases": ["02", "wine", "wines"],
        "folder": "02_wines_recognition",
        "metric": "accuracy",
        "requirement": WINES_REQ,
        "mode": "single",
    },
    "03_breast_cancer": {
        "aliases": ["03", "breast_cancer", "cancer"],
        "folder": "03_breast_cancer",
        "metric": "accuracy",
        "requirement": BREAST_CANCER_REQ,
        "mode": "single",
    },
    "04_titanic": {
        "aliases": ["04", "titanic"],
        "folder": "04_titanic",
        "metric": "accuracy",
        "requirement": bench_prompts.TITANIC_REQ,
        "mode": "split",
    },
    "05_house-prices-advanced-regression-techniques": {
        "aliases": ["05", "house", "house_prices"],
        "folder": "05_house-prices-advanced-regression-techniques",
        "metric": "RMSE(log SalePrice)",
        "requirement": bench_prompts.HOUSE_PRICES_ADVANCED_REGRESSION_TECHNIQUES_REQ,
        "mode": "split",
    },
    "06_santander-customer-transaction-prediction": {
        "aliases": ["06", "santander_tx", "transaction"],
        "folder": "06_santander-customer-transaction-prediction",
        "metric": "AUC",
        "requirement": bench_prompts.SANTANDER_CUSTOMER_TRANSACTION_PREDICTION_REQ,
        "mode": "split",
    },
    "07_icr-identify-age-related-conditions": {
        "aliases": ["07", "icr"],
        "folder": "07_icr-identify-age-related-conditions",
        "metric": "F1",
        "requirement": bench_prompts.ICR_IDENTITY_AGE_RELATED_CONDITIONS_REQ,
        "mode": "split",
    },
    "08_santander-value-prediction-challenge": {
        "aliases": ["08", "santander_value", "value"],
        "folder": "08_santander-value-prediction-challenge",
        "metric": "RMSLE",
        "requirement": bench_prompts.SANTANDER_VALUE_PREDICTION_CHALLENGE_REQ,
        "mode": "split",
    },
}


def _alias_map() -> dict[str, str]:
    mapping = {"all": "all"}
    for task_id, spec in TASKS.items():
        mapping[task_id] = task_id
        for alias in spec["aliases"]:
            mapping[alias.lower()] = task_id
    return mapping


def resolve_tasks(names: list[str]) -> list[str]:
    mapping = _alias_map()
    if not names or names == ["all"]:
        return list(TASKS.keys())

    resolved = []
    for name in names:
        key = name.lower()
        if key not in mapping:
            choices = ", ".join(sorted(mapping.keys()))
            raise SystemExit(f"Unknown task {name!r}. Choose from: {choices}")
        if mapping[key] == "all":
            return list(TASKS.keys())
        if mapping[key] not in resolved:
            resolved.append(mapping[key])
    return resolved


def _data_dir(folder: str) -> Path:
    matches = sorted(DATA_ROOT.glob(f"{folder}*"))
    if matches:
        return matches[0]
    return DATA_ROOT / folder


def validate_data(task_id: str) -> Path:
    spec = TASKS[task_id]
    data_dir = _data_dir(spec["folder"])
    if spec["mode"] == "single":
        dataset = data_dir / "dataset.csv"
        if not dataset.exists():
            raise SystemExit(
                f"Missing dataset for {task_id}: {dataset}\n"
                f"Run: python scripts/download_mlbench_data.py --tasks sklearn"
            )
        return data_dir

    train = data_dir / "split_train.csv"
    eval_csv = data_dir / "split_eval.csv"
    missing = [p for p in (train, eval_csv) if not p.exists()]
    if missing:
        raise SystemExit(
            f"Missing data for {task_id}:\n"
            + "\n".join(f"  - {p}" for p in missing)
            + "\nRun: python scripts/download_mlbench_data.py --tasks kaggle"
        )
    return data_dir


def build_prompt(task_id: str, data_dir: Path) -> str:
    spec = TASKS[task_id]
    requirement = spec["requirement"]
    if spec["mode"] == "single":
        dataset = data_dir / "dataset.csv"
        return (
            f"{requirement}\n\n"
            f"Dataset path: {dataset}\n"
            f"Load data from this CSV file."
        )

    train = data_dir / "split_train.csv"
    eval_csv = data_dir / "split_eval.csv"
    return (
        f"{requirement}\n\n"
        f"Train data path: {train}\n"
        f"Eval data path:  {eval_csv}\n"
        f"Use the eval data only for final evaluation, not for training."
    )


def append_result(output_path: Path, record: dict):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _write_log_header(log_path: Path, task_id: str, mas_path: Path, prompt: str, started: datetime):
    body = log_path.read_text(encoding="utf-8") if log_path.exists() else ""
    header = (
        f"# MLBench run log\n"
        f"# task      : {task_id}\n"
        f"# mas       : {mas_path}\n"
        f"# started   : {started.isoformat(timespec='seconds')}\n"
        f"# log file  : {log_path}\n"
        f"{'=' * 60}\n"
        f"# Prompt\n"
        f"{'=' * 60}\n"
        f"{prompt.strip()}\n"
        f"{'=' * 60}\n"
        f"# Execution trace\n"
        f"{'=' * 60}\n"
    )
    log_path.write_text(header + body, encoding="utf-8")


def _save_manifest(session_dir: Path, session_meta: dict):
    manifest_path = session_dir / "manifest.json"
    manifest_path.write_text(json.dumps(session_meta, indent=2, ensure_ascii=False), encoding="utf-8")


def run_task(
    task_id: str,
    mas_path: Path,
    output_path: Path,
    session_dir: Path,
) -> dict:
    data_dir = validate_data(task_id)
    spec = TASKS[task_id]
    prompt = build_prompt(task_id, data_dir)
    log_path = session_dir / f"{task_id}.log"

    print(f"\n{'=' * 60}")
    print(f">>> {task_id}  (metric: {spec['metric']})")
    print(f"    MAS: {mas_path}")
    print(f"    Log: {log_path}")
    print(f"{'=' * 60}\n")

    started = datetime.now()
    result, tokens = run_mas_test(str(mas_path), prompt, log_path=str(log_path))
    finished = datetime.now()
    _write_log_header(log_path, task_id, mas_path, prompt, started)

    record = {
        "task": task_id,
        "metric": spec["metric"],
        "mas": str(mas_path),
        "data_dir": str(data_dir),
        "result": result,
        "tokens": tokens,
        "log_path": str(log_path),
        "session_dir": str(session_dir),
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": finished.isoformat(timespec="seconds"),
        "duration_sec": round((finished - started).total_seconds(), 1),
    }
    append_result(output_path, record)

    print("\n========== FINAL RESULT ==========")
    print(result)
    print(f"Tokens: {tokens} | Duration: {record['duration_sec']}s")
    print(f"Result  -> {output_path}")
    print(f"Process -> {log_path}")
    return record


def print_task_list():
    print("Available MLBench tasks:\n")
    for task_id, spec in TASKS.items():
        aliases = ", ".join(spec["aliases"])
        print(f"  {task_id}")
        print(f"    aliases : {aliases}")
        print(f"    metric  : {spec['metric']}")
        print(f"    data    : {spec['folder']} ({spec['mode']})")
        print()


def print_summary(output_path: Path):
    if not output_path.exists():
        raise SystemExit(f"No results file: {output_path}")
    print(f"Results in {output_path}:\n")
    for line in output_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        preview = str(r.get("result", "")).replace("\n", " ")[:120]
        print(
            f"- {r['task']} | {r.get('metric', '?')} | "
            f"tokens={r.get('tokens', '?')} | {r.get('duration_sec', '?')}s"
        )
        if r.get("log_path"):
            print(f"  log: {r['log_path']}")
        print(f"  {preview}...\n")


def parse_args():
    parser = argparse.ArgumentParser(description="Run ML-Benchmark tasks with a MAS JSON config")
    parser.add_argument(
        "--tasks",
        nargs="+",
        default=["all"],
        help="Task id or alias (e.g. titanic 04 05 all). Use --list to see options.",
    )
    parser.add_argument(
        "--mas",
        type=Path,
        default=DEFAULT_MAS,
        help=f"Path to MAS JSON (default: {DEFAULT_MAS.relative_to(ROOT)})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Append results to this JSONL file (default: {DEFAULT_OUTPUT.relative_to(ROOT)})",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List available tasks and exit",
    )
    parser.add_argument(
        "--summary",
        type=Path,
        nargs="?",
        const=DEFAULT_OUTPUT,
        help="Print a summary of results JSONL and exit (default: workspace/mlbench_results.jsonl)",
    )
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=DEFAULT_LOG_DIR,
        help=f"Directory for per-run process logs (default: {DEFAULT_LOG_DIR.relative_to(ROOT)})",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Clear the output JSONL before running",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if args.list:
        print_task_list()
        return

    if args.summary is not None:
        print_summary(args.summary.resolve())
        return

    mas_path = args.mas.resolve()
    if not mas_path.exists():
        raise SystemExit(f"MAS file not found: {mas_path}")

    output_path = args.output.resolve()
    if args.fresh and output_path.exists():
        output_path.unlink()

    task_ids = resolve_tasks(args.tasks)
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_dir = args.log_dir.resolve() / session_id
    session_dir.mkdir(parents=True, exist_ok=True)

    session_meta = {
        "session_id": session_id,
        "mas": str(mas_path),
        "tasks": task_ids,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "results_file": str(output_path),
        "runs": [],
    }
    _save_manifest(session_dir, session_meta)

    print(f"Running {len(task_ids)} task(s): {', '.join(task_ids)}")
    print(f"Results -> {output_path}")
    print(f"Logs    -> {session_dir}/")

    records = []
    for task_id in task_ids:
        record = run_task(task_id, mas_path, output_path, session_dir)
        records.append(record)
        session_meta["runs"].append(record)
        session_meta["finished_at"] = datetime.now().isoformat(timespec="seconds")
        _save_manifest(session_dir, session_meta)

    print(f"\nDone. {len(records)} result(s) in {output_path}")
    print(f"Process logs in {session_dir}/")
    print("View summary:")
    print("  python scripts/run_mlbench.py --summary")


if __name__ == "__main__":
    main()
