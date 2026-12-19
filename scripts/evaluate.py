"""Thin entry point: evaluate the saved model.

    uv run scripts/evaluate.py

Like scripts/train.py, this just wires things together. The metric logic would
live in src/kaizen/ so it stays testable.
"""

from __future__ import annotations

from pathlib import Path

import joblib

from kaizen.data import load_data
from kaizen.features import build_features
from kaizen.predict import predict

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "model.pkl"


def main() -> None:
    if not MODEL_PATH.exists():
        raise SystemExit("No model found. Run `uv run scripts/train.py` first.")

    model = joblib.load(MODEL_PATH)
    df = load_data()
    X, y = build_features(df)
    preds = predict(model, X)

    # TODO: compare preds to y and print the metrics you care about.
    print(f"Scored {len(preds)} rows against {len(y)} labels.")


if __name__ == "__main__":
    main()
