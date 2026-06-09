#!/usr/bin/env python3
"""Download ML-Benchmark datasets into data/ml_benchmark/.

Tasks 01-03 use sklearn built-in datasets (no download).
Task 04 (Titanic) is bundled in the repo under data/ml_benchmark/04_titanic/.
Tasks 05-08 require Kaggle credentials (see kaggle_configured()).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = ROOT / "data" / "ml_benchmark"

KAGGLE_COMPETITIONS = {
    "05_house-prices-advanced-regression-techniques": "house-prices-advanced-regression-techniques",
    "06_santander-customer-transaction-prediction": "santander-customer-transaction-prediction",
    "07_icr-identify-age-related-conditions": "icr-identify-age-related-conditions",
    "08_santander-value-prediction-challenge": "santander-value-prediction-challenge",
}


def get_kaggle_token() -> str | None:
    token = os.environ.get("KAGGLE_API_TOKEN", "").strip()
    if token:
        return token
    access_token = Path.home() / ".kaggle" / "access_token"
    if access_token.exists():
        return access_token.read_text().strip()
    return None


def kaggle_configured() -> bool:
    if get_kaggle_token():
        return True
    return (Path.home() / ".kaggle" / "kaggle.json").exists()


def kaggle_cli_supports_token() -> bool:
    if not shutil.which("kaggle"):
        return False
    try:
        out = subprocess.run(
            ["kaggle", "-v"],
            capture_output=True,
            text=True,
            check=True,
        )
        version = out.stdout.strip().split()[-1]
        major, minor, *_ = (int(x) for x in version.split("."))
        return (major, minor) >= (1, 8)
    except (subprocess.CalledProcessError, ValueError, IndexError):
        return False


def run_split():
    split_script = DATA_ROOT / "split.py"
    if not split_script.exists():
        print(f"Missing {split_script}")
        return False
    subprocess.run([sys.executable, str(split_script)], cwd=DATA_ROOT, check=True)
    return True


def _competition_rules_url(competition: str) -> str:
    return f"https://www.kaggle.com/c/{competition}/rules"


def _download_kaggle_competition_http(competition: str, zip_path: Path, token: str):
    url = f"https://www.kaggle.com/api/v1/competitions/data/download-all/{competition}"
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            zip_path.write_bytes(response.read())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        message = body
        try:
            message = json.loads(body).get("message", body)
        except json.JSONDecodeError:
            pass
        if exc.code == 403:
            raise SystemExit(
                f"Kaggle refused download for {competition}: {message}\n"
                f"Open this page while logged in, join the competition, and accept the rules:\n"
                f"  {_competition_rules_url(competition)}"
            ) from exc
        raise SystemExit(f"Kaggle download failed ({exc.code}): {message}") from exc


def _download_kaggle_competition_cli(competition: str, raw_dir: Path):
    subprocess.run(
        ["kaggle", "competitions", "download", "-c", competition, "-p", str(raw_dir)],
        check=True,
    )


def download_kaggle_competition(folder_name: str, competition: str):
    raw_dir = DATA_ROOT / folder_name / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    zip_path = raw_dir / f"{competition}.zip"

    print(f"Downloading {competition} -> {raw_dir}")
    token = get_kaggle_token()
    if token:
        _download_kaggle_competition_http(competition, zip_path, token)
    elif kaggle_cli_supports_token():
        _download_kaggle_competition_cli(competition, raw_dir)
    else:
        _download_kaggle_competition_cli(competition, raw_dir)

    if zip_path.exists():
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(raw_dir)
        zip_path.unlink()

    train_csv = raw_dir / "train.csv"
    if not train_csv.exists():
        raise FileNotFoundError(f"train.csv not found after download: {raw_dir}")


def export_sklearn_datasets():
    try:
        from sklearn import datasets
        import pandas as pd
    except ImportError as exc:
        raise SystemExit("Install scikit-learn and pandas first.") from exc

    specs = {
        "01_iris": ("iris", datasets.load_iris),
        "02_wines_recognition": ("wine", datasets.load_wine),
        "03_breast_cancer": ("breast_cancer", datasets.load_breast_cancer),
    }
    for folder, (_, loader) in specs.items():
        out_dir = DATA_ROOT / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        data = loader(as_frame=True)
        df = data.frame.copy()
        df["target"] = data.target
        out = out_dir / "dataset.csv"
        df.to_csv(out, index=False)
        print(f"Wrote sklearn dataset: {out}")


def ensure_titanic():
    titanic_raw = DATA_ROOT / "04_titanic" / "raw" / "train.csv"
    if titanic_raw.exists():
        print(f"Titanic already present: {titanic_raw}")
        return
    raise FileNotFoundError(
        "Titanic data missing. Re-clone or copy data/ml_benchmark/04_titanic from the repo."
    )


def main():
    parser = argparse.ArgumentParser(description="Download ML-Benchmark datasets")
    parser.add_argument(
        "--tasks",
        nargs="+",
        default=["all"],
        choices=["all", "sklearn", "titanic", "kaggle"],
        help="Which dataset groups to prepare",
    )
    args = parser.parse_args()
    tasks = set(args.tasks)
    if "all" in tasks:
        tasks = {"sklearn", "titanic", "kaggle"}

    DATA_ROOT.mkdir(parents=True, exist_ok=True)

    if "sklearn" in tasks:
        export_sklearn_datasets()

    if "titanic" in tasks:
        ensure_titanic()

    if "kaggle" in tasks:
        if not kaggle_configured():
            raise SystemExit(
                "Kaggle not configured.\n"
                "Option A (recommended): create a token at https://www.kaggle.com/settings/api\n"
                "  export KAGGLE_API_TOKEN=KGAT_...\n"
                "  or: mkdir -p ~/.kaggle && echo KGAT_... > ~/.kaggle/access_token && chmod 600 ~/.kaggle/access_token\n"
                "Option B (legacy): save ~/.kaggle/kaggle.json and use kaggle CLI >= 1.8 (Python >= 3.11)."
            )
        if not get_kaggle_token() and not shutil.which("kaggle"):
            raise SystemExit(
                "No Kaggle token found and kaggle CLI is missing.\n"
                "Set KAGGLE_API_TOKEN / ~/.kaggle/access_token, or run: pip install 'kaggle>=1.8' (Python >= 3.11)."
            )
        for folder, competition in KAGGLE_COMPETITIONS.items():
            download_kaggle_competition(folder, competition)

    if "titanic" in tasks or "kaggle" in tasks:
        run_split()

    print(f"\nDone. Data directory: {DATA_ROOT}")
    print("Example Titanic paths:")
    print(f"  train: {DATA_ROOT}/04_titanic/split_train.csv")
    print(f"  eval:  {DATA_ROOT}/04_titanic/split_eval.csv")


if __name__ == "__main__":
    main()
