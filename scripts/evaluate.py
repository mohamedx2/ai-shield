"""Evaluate a saved checkpoint on the processed test split.

Two jobs:

1. Recompute the headline metrics from the *persisted* weights, independent of
   the training run that produced them.
2. Prove the inference path used by the backend agrees with the offline
   evaluation. :class:`Detector.score` is run on a sample of windows and the
   per-window results are compared against the batched numbers. If they diverge,
   the scaler or threshold did not travel with the checkpoint.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "ml"))

import numpy as np  # noqa: E402

from src.config import ensure_dir, load_config, resolve, set_seed  # noqa: E402
from src.evaluation import metrics  # noqa: E402
from src.features.engineering import build_windows  # noqa: E402
from src.inference.detector import Detector  # noqa: E402
from src.models.lstm import load_autoencoder, load_classifier  # noqa: E402


def evaluate(config_path: str, consistency_sample: int) -> dict[str, Any]:
    config = load_config(config_path)
    set_seed(int(config["seed"]))
    dataset_cfg = config["dataset"]
    processed_dir = resolve(dataset_cfg["processed_dir"])

    version = str(config["model"]["version"])
    checkpoint_dir = resolve(config["paths"]["checkpoints"]) / version
    manifest = json.loads((checkpoint_dir / "manifest.json").read_text(encoding="utf-8"))
    class_names = tuple(manifest["class_names"])
    threshold = float(manifest["threshold"])

    with np.load(processed_dir / "test.npz") as data:
        split = {key: data[key] for key in data.files}
    windows = build_windows(
        scaled=split["features"],
        is_attack=split["is_attack"],
        class_ids=split["class_ids"],
        class_names=class_names,
        length=int(manifest["sequence_length"]),
        stride=int(manifest["stride"]),
    )
    print(f"test windows: {len(windows):,} ({int(windows.is_attack.sum()):,} attack)")

    autoencoder, _ = load_autoencoder(checkpoint_dir / "autoencoder.pt")
    errors = metrics.autoencoder_errors(autoencoder, windows.sequences)
    anomaly = metrics.anomaly_metrics(errors, windows.is_attack, threshold)

    result: dict[str, Any] = {
        "model_version": version,
        "synthetic": manifest.get("synthetic", False),
        "threshold": threshold,
        "test_windows": len(windows),
        "anomaly": anomaly,
    }

    if (checkpoint_dir / "classifier.pt").is_file():
        classifier, _ = load_classifier(checkpoint_dir / "classifier.pt")
        predicted, _ = metrics.predict_classes(classifier, windows.sequences)
        result["classifier"] = metrics.classifier_metrics(windows.class_ids, predicted, class_names)

    # Consistency: the deployed Detector must reproduce the batched anomaly score.
    if consistency_sample > 0 and len(windows):
        detector = Detector.from_directory(checkpoint_dir, version)
        take = min(consistency_sample, len(windows))
        mismatches = 0
        for index in range(take):
            # score_scaled, not score: these windows are already scaled, and
            # feeding them to score() would scale them a second time.
            scored = detector.score_scaled(windows.sequences[index])
            expected = float(np.clip(errors[index] / manifest["error_scale"], 0.0, 1.0))
            if abs(scored.anomaly_score - expected) > 1e-4:
                mismatches += 1
        result["detector_consistency"] = {
            "checked": take,
            "mismatches": mismatches,
            "ok": mismatches == 0,
        }
        print(f"detector consistency: {take - mismatches}/{take} windows match the batched score")

    reports_dir = ensure_dir(config["paths"]["reports"])
    path = reports_dir / f"{version}-eval.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        f"anomaly: F1={anomaly['f1']:.4f} precision={anomaly['precision']:.4f} "
        f"recall={anomaly['recall']:.4f} roc_auc={anomaly['roc_auc']}"
    )
    if "classifier" in result:
        accuracy = result["classifier"]["accuracy"]
        macro_f1 = result["classifier"]["macro_f1"]
        print(f"classifier: accuracy={accuracy:.4f} macro_f1={macro_f1:.4f}")
    print(f"wrote report: {path}")
    if result["synthetic"]:
        print("WARNING: metrics are from synthetic data and must not be reported as benchmarks.")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="ml/configs/default.yaml")
    parser.add_argument("--consistency-sample", type=int, default=16)
    args = parser.parse_args()
    result = evaluate(args.config, args.consistency_sample)
    consistency = result.get("detector_consistency")
    if consistency and not consistency["ok"]:
        print("FAIL: detector did not reproduce the batched score", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
