"""Measure the anomaly gate on a synthetic attack scenario (ADR-009) against SPEC INV-12.

Usage:  uv run python scripts/evaluate_anomaly.py --seeds 5 --out reports/anomaly_eval.json
Runs in a temporary folder: nothing synthetic touches data/ (INV-08).
"""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import date
from pathlib import Path

from kaizen.anomaly import burst_independence_test, evaluate_gate, write_attack_scenario
from kaizen.pipeline import LakePaths, PipelineConfig, run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=5)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    config = PipelineConfig(per_category_limit=1000)
    runs = []
    for seed in range(args.seeds):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            labels = write_attack_scenario(tmp / "source", seed=seed)
            run_pipeline(tmp / "source", tmp / "lake", replay_until=date(2023, 9, 30), config=config)
            gold = LakePaths(tmp / "lake").gold
            runs.append({
                "seed": seed,
                "gate": evaluate_gate(gold, labels),
                "chi2_verified_vs_high_volume_day": burst_independence_test(gold, include_synthetic=True),
            })
    report = {
        "runs": runs,
        "mean_recall": sum(r["gate"]["recall"] for r in runs) / len(runs),
        "mean_false_positive_rate": sum(r["gate"]["false_positive_rate"] for r in runs) / len(runs),
        "all_pass_inv12": all(r["gate"]["passes_inv12"] for r in runs),
    }
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)


if __name__ == "__main__":
    main()
