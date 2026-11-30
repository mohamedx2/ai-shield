"""Train the LSTM autoencoder and/or classifier and write a metrics report.

Reproducibility contract: the seed, the exact config, the class list, the
threshold and the error scale are all recorded beside the weights. A report
always states whether it came from real CIC-IDS2017 or the synthetic smoke-test
dataset, so a synthetic number can never be quoted as a benchmark.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "ml"))

import numpy as np  # noqa: E402

from src.config import ensure_dir, load_config, resolve, set_seed  # noqa: E402
from src.evaluation import metrics  # noqa: E402
from src.features.engineering import WindowSet, build_windows  # noqa: E402
from src.models.lstm import save_checkpoint  # noqa: E402
from src.training.loop import train_autoencoder, train_classifier  # noqa: E402


def _load_split(path: Path) -> dict[str, np.ndarray]:
    with np.load(path) as data:
        return {key: data[key] for key in data.files}


def _windows(
    split: dict[str, np.ndarray], class_names: tuple[str, ...], length: int, stride: int
) -> WindowSet:
    return build_windows(
        scaled=split["features"],
        is_attack=split["is_attack"],
        class_ids=split["class_ids"],
        class_names=class_names,
        length=length,
        stride=stride,
    )


def _describe(name: str, windows: WindowSet) -> str:
    attacks = int(windows.is_attack.sum())
    normal = len(windows) - attacks
    return f"  {name}: {len(windows):,} windows ({attacks:,} attack, {normal:,} normal)"


def _update_manifest(path: Path, updates: dict[str, Any]) -> dict[str, Any]:
    manifest: dict[str, Any] = {}
    if path.is_file():
        manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest.update(updates)
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def run(config_path: str, task: str) -> dict[str, Any]:
    config = load_config(config_path)
    seed = int(config["seed"])
    set_seed(seed)

    dataset_cfg = config["dataset"]
    features_cfg = config["features"]
    processed_dir = resolve(dataset_cfg["processed_dir"])
    meta_path = processed_dir / "meta.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"{meta_path} missing; run scripts/prepare_dataset.py first")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    class_names = tuple(meta["class_names"])
    length = int(features_cfg["sequence_length"])
    stride = int(features_cfg["stride"])
    n_features = len(meta["feature_columns"])

    print("building windows ...")
    train = _windows(_load_split(processed_dir / "train.npz"), class_names, length, stride)
    val = _windows(_load_split(processed_dir / "val.npz"), class_names, length, stride)
    test = _windows(_load_split(processed_dir / "test.npz"), class_names, length, stride)
    print(_describe("train", train))
    print(_describe("val", val))
    print(_describe("test", test))

    version = str(config["model"]["version"])
    checkpoints = ensure_dir(config["paths"]["checkpoints"]) / version
    # A version directory is immutable once it holds a model (§32). Retraining one
    # head into it is allowed, but only on the feature set it was trained with:
    # mixing a scaler for one column list with weights for another yields a
    # checkpoint that loads cleanly and cannot score a single real window.
    existing = checkpoints / "manifest.json"
    if existing.is_file():
        old_columns = json.loads(existing.read_text(encoding="utf-8")).get("feature_columns")
        if old_columns is not None and old_columns != meta["feature_columns"]:
            raise SystemExit(
                f"refusing to train into {checkpoints}: it holds a model on "
                f"{len(old_columns)} features, the processed data has "
                f"{len(meta['feature_columns'])}. Bump model.version in the config."
            )
    checkpoints.mkdir(parents=True, exist_ok=True)

    manifest_updates: dict[str, Any] = {
        "model_version": version,
        "class_names": list(class_names),
        "feature_columns": meta["feature_columns"],
        "n_features": n_features,
        "sequence_length": length,
        "stride": stride,
        "synthetic": meta.get("synthetic", False),
        "seed": seed,
        "trained_at": datetime.now(UTC).isoformat(),
        "config_path": config["_config_path"],
    }
    report: dict[str, Any] = {
        "model_version": version,
        "synthetic": meta.get("synthetic", False),
        "seed": seed,
        "task": task,
        "windows": {"train": len(train), "val": len(val), "test": len(test)},
    }

    if task in ("autoencoder", "all"):
        normal_train = train.sequences[~train.is_attack]
        benign_val = val.sequences[~val.is_attack]
        if len(normal_train) == 0 or len(benign_val) == 0:
            raise RuntimeError(
                "no normal training/validation windows: the autoencoder has nothing to "
                "learn 'normal' from. Check the label mapping and that the frame kept its "
                "temporal order (windows must not be built over shuffled rows)."
            )
        print(f"training autoencoder on {len(normal_train):,} normal windows ...")
        autoencoder, history = train_autoencoder(
            normal_train, benign_val, config["model"]["autoencoder"], seed
        )
        save_checkpoint(
            autoencoder,
            checkpoints / "autoencoder.pt",
            metadata={
                "n_features": n_features,
                "hidden_size": int(config["model"]["autoencoder"]["hidden_size"]),
                "latent_size": int(config["model"]["autoencoder"]["latent_size"]),
                "num_layers": int(config["model"]["autoencoder"]["num_layers"]),
                "dropout": float(config["model"]["autoencoder"]["dropout"]),
            },
        )

        val_errors = metrics.autoencoder_errors(autoencoder, val.sequences)
        benign_val_errors = val_errors[~val.is_attack]
        selection = metrics.select_threshold(
            benign_errors=benign_val_errors,
            all_errors=val_errors,
            is_attack=val.is_attack,
            percentiles=[float(p) for p in config["threshold"]["search_percentiles"]],
        )
        error_scale = metrics.choose_error_scale(
            benign_val_errors, float(config["threshold"]["normalise_quantile"])
        )
        test_errors = metrics.autoencoder_errors(autoencoder, test.sequences)
        report["autoencoder"] = {
            "history": history.as_dict(),
            "validation_threshold": selection,
            "error_scale": error_scale,
            "test": metrics.anomaly_metrics(test_errors, test.is_attack, selection["threshold"]),
        }
        manifest_updates["threshold"] = selection["threshold"]
        manifest_updates["error_scale"] = error_scale
        print(
            f"  AE test anomaly F1={report['autoencoder']['test']['f1']:.4f} "
            f"recall={report['autoencoder']['test']['recall']:.4f} "
            f"precision={report['autoencoder']['test']['precision']:.4f}"
        )

    if task in ("classifier", "all"):
        print(f"training classifier on {len(train):,} windows ...")
        classifier, history = train_classifier(
            train.sequences,
            train.class_ids,
            val.sequences,
            val.class_ids,
            config["model"]["classifier"],
            n_classes=len(class_names),
            seed=seed,
        )
        save_checkpoint(
            classifier,
            checkpoints / "classifier.pt",
            metadata={
                "n_features": n_features,
                "n_classes": len(class_names),
                "hidden_size": int(config["model"]["classifier"]["hidden_size"]),
                "num_layers": int(config["model"]["classifier"]["num_layers"]),
                "dropout": float(config["model"]["classifier"]["dropout"]),
            },
        )
        predicted, confidence = metrics.predict_classes(classifier, test.sequences)
        report["classifier"] = {
            "history": history.as_dict(),
            "test": metrics.classifier_metrics(test.class_ids, predicted, class_names),
            "mean_confidence": float(np.mean(confidence)) if len(confidence) else None,
        }
        print(
            f"  classifier test accuracy={report['classifier']['test']['accuracy']:.4f} "
            f"macro_f1={report['classifier']['test']['macro_f1']:.4f}"
        )

    # The scaler travels with the weights, so it is written only once training
    # has succeeded: an interrupted run must not leave a new scaler beside old
    # weights (which is how v1 once ended up with a 60-feature scaler).
    shutil.copyfile(processed_dir / "scaler.joblib", checkpoints / "scaler.joblib")
    _update_manifest(checkpoints / "manifest.json", manifest_updates)

    reports_dir = ensure_dir(config["paths"]["reports"])
    report_path = reports_dir / f"{version}-{task}.json"
    report["checkpoint_dir"] = str(checkpoints)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"wrote report: {report_path}")
    if report["synthetic"]:
        print("WARNING: metrics are from synthetic data and must not be reported as benchmarks.")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="ml/configs/default.yaml")
    parser.add_argument("--task", choices=["autoencoder", "classifier", "all"], default="all")
    args = parser.parse_args()
    run(args.config, args.task)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
