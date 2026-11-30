"""Turn the raw dataset into scaled, split, model-ready arrays.

Produces, under ``dataset.processed_dir``:

* ``scaler.joblib``            - fitted on the training split only
* ``train.npz``/``val.npz``/``test.npz`` - scaled features + labels per split
* ``meta.json``                - feature list, class list, sizes, cleaning report

Windows are built at train time from these flow-level arrays rather than stored,
which keeps the processed artifacts small and the stride tunable without
re-running preparation.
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

from src.config import ensure_dir, load_config, resolve  # noqa: E402
from src.datasets import cicids2017  # noqa: E402
from src.features.engineering import FlowScaler, contiguous_split, select_features  # noqa: E402
from src.preprocessing.clean import LabelTaxonomy, clean  # noqa: E402


def _class_index(class_names: tuple[str, ...], label: str) -> int:
    return class_names.index(label)


def prepare(config_path: str) -> dict[str, Any]:
    config = load_config(config_path)
    dataset_cfg = config["dataset"]
    features_cfg = config["features"]
    label_cfg = config["labels"]
    seed = int(config["seed"])

    raw_dir = resolve(dataset_cfg["raw_dir"])
    processed_dir = ensure_dir(dataset_cfg["processed_dir"])

    print(f"loading raw CSVs from {raw_dir}")
    raw = cicids2017.load(raw_dir, dataset_cfg.get("files"))
    print(f"  {len(raw):,} raw rows")

    taxonomy = LabelTaxonomy.from_config(label_cfg)
    class_names: tuple[str, ...] = ("normal", *sorted(taxonomy.class_names))
    class_ids = {name: index for index, name in enumerate(class_names)}

    cleaned, feature_columns, report = clean(
        raw,
        taxonomy=taxonomy,
        label_column=dataset_cfg["label_column"],
        seed=seed,
        max_rows_per_file=dataset_cfg.get("max_rows_per_file"),
    )
    print(
        f"  {report.rows_out:,} rows after cleaning "
        f"(dropped {report.dropped_unknown_label} unknown-label)"
    )
    if report.unknown_labels:
        # ensure_ascii: raw labels can carry characters the Windows console
        # codepage cannot encode, which would otherwise crash the print.
        print(f"  unknown labels seen: {json.dumps(report.unknown_labels, ensure_ascii=True)}")

    splits = contiguous_split(cleaned, config["split"])
    for name, part in splits.items():
        print(f"  split {name}: {len(part):,} rows")

    feature_columns, dropped_features = select_features(splits["train"], feature_columns)
    print(
        f"  kept {len(feature_columns)} features "
        f"(dropped {len(dropped_features)}: "
        f"constant/duplicate/zero-variance/near-constant)"
    )

    scaler = FlowScaler.fit(
        splits["train"][feature_columns],
        kind=features_cfg["scaler"],
        clip_quantile=float(features_cfg["clip_quantile"]),
    )
    scaler.save(processed_dir / "scaler.joblib")

    sizes: dict[str, int] = {}
    class_windows: dict[str, dict[str, int]] = {}
    for name, part in splits.items():
        scaled = scaler.transform(part[feature_columns])
        is_attack = part["is_attack"].to_numpy(dtype=bool)
        ids = np.array([class_ids[label] for label in part["label"]], dtype=np.int64)
        np.savez_compressed(
            processed_dir / f"{name}.npz",
            features=scaled,
            is_attack=is_attack,
            class_ids=ids,
        )
        sizes[name] = len(part)
        counts = part["label"].value_counts().to_dict()
        class_windows[name] = {str(k): int(v) for k, v in counts.items()}

    meta = {
        "dataset": dataset_cfg["name"],
        "seed": seed,
        "feature_columns": feature_columns,
        "dropped_features": dropped_features,
        "class_names": list(class_names),
        "sequence_length": int(features_cfg["sequence_length"]),
        "stride": int(features_cfg["stride"]),
        "sizes": sizes,
        "class_counts": class_windows,
        "cleaning_report": report.as_dict(),
        "synthetic": any("synthetic" in p.name.lower() for p in raw_dir.rglob("*.csv")),
    }
    (processed_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"wrote processed artifacts to {processed_dir}")
    if meta["synthetic"]:
        print("WARNING: synthetic dataset detected. Metrics from this run are NOT benchmarks.")
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="ml/configs/default.yaml")
    args = parser.parse_args()
    prepare(args.config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
