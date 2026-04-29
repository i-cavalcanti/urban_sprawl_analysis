#!/usr/bin/env python3
"""
Main entry point for the reproducibility package.

Edit config.yml to point to the local input data, then run:

    python main.py --config config.yml
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import yaml

ROOT = Path(__file__).resolve().parent


def load_config(config_path: Path) -> dict:
    with config_path.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    if not isinstance(config, dict):
        raise ValueError(f"Invalid config file: {config_path}")
    return config


def ensure_directories(config: dict) -> None:
    for key, value in config.get("paths", {}).items():
        if key.endswith("_dir") and value:
            (ROOT / value).mkdir(parents=True, exist_ok=True)
    for folder in ["data/raw", "data/interim", "data/processed", "outputs/figures", "outputs/tables", "logs", "docs"]:
        (ROOT / folder).mkdir(parents=True, exist_ok=True)


def run_command(cmd: list[str], log_file: Path | None = None) -> None:
    print("\n$ " + " ".join(cmd), flush=True)
    env = os.environ.copy()
    env.setdefault("MPLBACKEND", "Agg")
    env.setdefault("PROJECT_ROOT", str(ROOT))
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with log_file.open("a", encoding="utf-8") as log:
            log.write("\n" + "=" * 80 + "\n")
            log.write(datetime.now(timezone.utc).isoformat() + "\n")
            log.write("$ " + " ".join(cmd) + "\n")
            log.flush()
            completed = subprocess.run(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, text=True)
    else:
        completed = subprocess.run(cmd, cwd=ROOT, env=env, text=True)
    if completed.returncode != 0:
        raise SystemExit(f"Command failed with exit code {completed.returncode}: {' '.join(cmd)}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_files(paths: Iterable[Path]) -> Iterable[Path]:
    for base in paths:
        if not base.exists():
            continue
        if base.is_file():
            yield base
        else:
            for path in sorted(base.rglob("*")):
                if path.is_file() and path.name != ".gitkeep":
                    yield path


def write_hash_report(config: dict) -> Path:
    out = ROOT / config.get("outputs", {}).get("data_hash_report", "outputs/tables/data_hash_report.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in iter_files([ROOT / "data"]):
        rows.append({
            "relative_path": path.relative_to(ROOT).as_posix(),
            "size_bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["relative_path", "size_bytes", "sha256"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote hash report: {out.relative_to(ROOT)}")
    return out


def write_output_manifest(config: dict) -> Path:
    out = ROOT / config.get("outputs", {}).get("output_manifest", "outputs/tables/output_manifest.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    candidate_paths = []
    for section in ["interim", "processed"]:
        for key, value in config.get(section, {}).items():
            candidate_paths.append((section, key, ROOT / value))
    for path in iter_files([ROOT / "outputs"]):
        if path.name == out.name:
            continue
        candidate_paths.append(("outputs", path.stem, path))
    rows = []
    for section, key, path in candidate_paths:
        rows.append({
            "section": section,
            "name": key,
            "relative_path": path.relative_to(ROOT).as_posix() if path.is_absolute() else path.as_posix(),
            "exists": path.exists(),
            "size_bytes": path.stat().st_size if path.exists() and path.is_file() else "",
            "modified_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat() if path.exists() and path.is_file() else "",
        })
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["section", "name", "relative_path", "exists", "size_bytes", "modified_utc"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote output manifest: {out.relative_to(ROOT)}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the urban sprawl reproducibility pipeline.")
    parser.add_argument("--config", default="config.yml", help="Path to config.yml, relative to the project root.")
    parser.add_argument("--start-at", type=int, choices=[1, 2, 3, 5], default=1, help="First step to run. Step 4 is the interactive dashboard and is not executed here.")
    parser.add_argument("--stop-after", type=int, choices=[1, 2, 3, 5], default=5, help="Last step to run. Step 4 is the interactive dashboard and is not executed here.")
    parser.add_argument("--skip-figures", action="store_true", help="Skip execution of the figure notebook.")
    parser.add_argument("--skip-summary", action="store_true", help="Skip execution of the summary-table notebook.")
    parser.add_argument("--skip-hashes", action="store_true", help="Skip data hash and output manifest generation.")
    args = parser.parse_args()

    config_path = (ROOT / args.config).resolve()
    config = load_config(config_path)
    ensure_directories(config)

    log_file = None
    if config.get("reproducibility", {}).get("write_logs", True):
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        log_file = ROOT / config.get("paths", {}).get("logs_dir", "logs") / f"run_{timestamp}.log"
        print(f"Writing execution log to: {log_file.relative_to(ROOT)}")

    scripted_steps = [
        (1, [sys.executable, "code/01_build_climate_environment_changes.py", "--config", args.config]),
        (2, [sys.executable, "code/02_build_pollution_plot_tables.py", "--config", args.config]),
    ]
    for step_number, cmd in scripted_steps:
        if args.start_at <= step_number <= args.stop_after:
            run_command(cmd, log_file=log_file)

    if args.start_at <= 3 <= args.stop_after and not args.skip_figures:
        notebook = config.get("reproducibility", {}).get("figure_notebook", "code/03_generate_figures.ipynb")
        executed = config.get("reproducibility", {}).get("executed_figure_notebook", "outputs/tables/03_generate_figures_executed.ipynb")
        run_command([
            sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute", notebook,
            "--output", str((ROOT / executed).resolve()), "--ExecutePreprocessor.timeout=3600",
            f"--ExecutePreprocessor.cwd={ROOT}",
        ], log_file=log_file)

    if args.start_at <= 5 <= args.stop_after and not args.skip_summary:
        notebook = config.get("reproducibility", {}).get("summary_notebook", "code/05_summary_tables.ipynb")
        executed = config.get("reproducibility", {}).get("executed_summary_notebook", "outputs/tables/05_summary_tables_executed.ipynb")
        run_command([
            sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute", notebook,
            "--output", str((ROOT / executed).resolve()), "--ExecutePreprocessor.timeout=3600",
            f"--ExecutePreprocessor.cwd={ROOT}",
        ], log_file=log_file)

    if not args.skip_hashes:
        write_hash_report(config)
        write_output_manifest(config)

    print("\nPipeline run completed.")


if __name__ == "__main__":
    main()
