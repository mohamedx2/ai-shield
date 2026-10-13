"""Download the training dataset into ``data/raw``.

Primary path: pull CIC-IDS2017 from Kaggle with the official CLI. The CLI reads
credentials from ``~/.kaggle/kaggle.json`` (username + key) or, on newer
releases, from ``KAGGLE_API_TOKEN`` / ``~/.kaggle/access_token``. This script
accepts either form and never prints the secret.

A ``--synthetic`` mode writes a small, schema-compatible CSV so the whole
prepare -> train -> evaluate pipeline can be exercised without network access
or credentials. Synthetic results are labelled as such in every report and must
never be presented as real benchmarks.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "ml"))

from src.config import load_config, resolve  # noqa: E402


def _credentials_present() -> tuple[bool, str]:
    home = Path(os.path.expanduser("~"))
    if (home / ".kaggle" / "kaggle.json").is_file():
        return True, "~/.kaggle/kaggle.json"
    if (home / ".kaggle" / "access_token").is_file():
        return True, "~/.kaggle/access_token"
    if os.environ.get("KAGGLE_API_TOKEN"):
        return True, "KAGGLE_API_TOKEN"
    if os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY"):
        return True, "KAGGLE_USERNAME/KAGGLE_KEY"
    return False, ""


def _write_synthetic(raw_dir: Path, rows: int, seed: int) -> Path:
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(seed)
    feature_names = [
        "Destination Port",
        "Flow Duration",
        "Total Fwd Packets",
        "Total Backward Packets",
        "Total Length of Fwd Packets",
        "Total Length of Bwd Packets",
        "Fwd Packet Length Mean",
        "Bwd Packet Length Mean",
        "Flow Bytes/s",
        "Flow Packets/s",
        "Flow IAT Mean",
        "Flow IAT Std",
        "Fwd IAT Mean",
        "Bwd IAT Mean",
        "Min Packet Length",
        "Max Packet Length",
        "Packet Length Mean",
        "ACK Flag Count",
        "PSH Flag Count",
        "SYN Flag Count",
        "Average Packet Size",
        "Subflow Fwd Bytes",
        "Init_Win_bytes_forward",
    ]
    features = rng.lognormal(mean=4.0, sigma=1.5, size=(rows, len(feature_names)))

    labels = ["BENIGN", "DoS Hulk", "PortScan", "DDoS", "FTP-Patator", "Bot", "Infiltration"]

    # Emit contiguous bursts, not i.i.d. labels. Real captures have long benign
    # periods punctuated by attack campaigns; i.i.d. labels make every 30-flow
    # window contain an attack and leave the autoencoder with nothing to learn
    # "normal" from.
    chosen: list[int] = []
    while len(chosen) < rows:
        block_label = 0 if rng.random() < 0.65 else int(rng.integers(1, len(labels)))
        block = int(rng.integers(200, 900))
        chosen.extend([block_label] * block)
    chosen = chosen[:rows]
    chosen_array = np.asarray(chosen)

    # Push attack rows away from normal so a small model can separate them.
    attack_mask = chosen_array != 0
    features[attack_mask] *= rng.uniform(1.5, 4.0, size=(int(attack_mask.sum()), 1))

    frame = pd.DataFrame(features, columns=feature_names)
    frame["Label"] = [labels[i] for i in chosen]
    raw_dir.mkdir(parents=True, exist_ok=True)
    destination = raw_dir / "synthetic-ids.csv"
    frame.to_csv(destination, index=False)
    return destination


def _download_kaggle(slug: str, raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "kaggle",
        "datasets",
        "download",
        "-d",
        slug,
        "-p",
        str(raw_dir),
        "--unzip",
    ]
    print(f"$ {' '.join(command)}")
    subprocess.run(command, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="ml/configs/default.yaml")
    parser.add_argument("--all", action="store_true", help="Download every dataset in the config")
    parser.add_argument(
        "--synthetic",
        action="store_true",
        help="Write a small schema-compatible CSV instead of downloading (no network).",
    )
    parser.add_argument("--synthetic-rows", type=int, default=6000)
    parser.add_argument("--check", action="store_true", help="Only report credential status")
    args = parser.parse_args()

    config = load_config(args.config)
    dataset_cfg = config["dataset"]
    raw_dir = resolve(dataset_cfg["raw_dir"])
    slug = dataset_cfg["kaggle_slug"]

    present, source = _credentials_present()
    print(f"kaggle credentials: {'found (' + source + ')' if present else 'NOT FOUND'}")

    if args.check:
        return 0 if present else 2

    if args.synthetic:
        path = _write_synthetic(raw_dir, args.synthetic_rows, int(config["seed"]))
        print(f"wrote synthetic dataset: {path} ({args.synthetic_rows} rows)")
        print("NOTE: synthetic data is for pipeline testing only, not for reported metrics.")
        return 0

    existing = list(raw_dir.rglob("*.csv")) if raw_dir.is_dir() else []
    if existing:
        print(f"{len(existing)} CSV file(s) already present under {raw_dir}; skipping download.")
        return 0

    if not present:
        print(
            "No Kaggle credentials. Place kaggle.json in ~/.kaggle/, or set KAGGLE_API_TOKEN,\n"
            "or rerun with --synthetic to test the pipeline without the real dataset.",
            file=sys.stderr,
        )
        return 2

    _download_kaggle(slug, raw_dir)
    downloaded = list(raw_dir.rglob("*.csv"))
    print(f"downloaded {len(downloaded)} CSV file(s) into {raw_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
