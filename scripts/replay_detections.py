"""Replay real CIC-IDS2017 flows through the running API's detector.

Reads one raw CSV, cuts it into windows of ``sequence_length`` flows in the
model's own feature order (from the checkpoint manifest), and POSTs each window
to ``/api/v1/detections``. Every detection is scored by the deployed model and
persisted; nothing is simulated here.

Usage:
    python scripts/replay_detections.py --file Wednesday-workingHours.pcap_ISCX.csv --windows 120
    python scripts/replay_detections.py \
        --file Friday-WorkingHours-Afternoon-PortScan.pcap_ISCX.csv --mix --windows 200

The admin token is read from ``.env`` (API_ADMIN_TOKEN) and never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def read_env_token(env_path: Path) -> str:
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("API_ADMIN_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("API_ADMIN_TOKEN not found in .env")


def load_manifest(checkpoints: Path) -> dict:
    manifests = sorted(checkpoints.glob("*/manifest.json"))
    if not manifests:
        raise SystemExit(f"no checkpoint manifest under {checkpoints}")
    return json.loads(manifests[-1].read_text(encoding="utf-8"))


def windows_from_csv(
    path: Path, columns: list[str], seq: int, stride: int, mix: bool
) -> Iterator[tuple[np.ndarray, str]]:
    frame = pd.read_csv(path, low_memory=False)
    frame.columns = [c.strip() for c in frame.columns]
    missing = [c for c in columns if c not in frame.columns]
    if missing:
        raise SystemExit(f"{path.name} lacks model columns: {missing[:5]}")
    feats = frame[columns].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    keep = feats.notna().all(axis=1)
    feats, labels = (
        feats[keep].to_numpy(dtype=np.float64),
        frame.loc[keep, "Label"].astype(str).str.strip(),
    )
    labels = labels.to_numpy()
    starts = list(range(0, len(feats) - seq + 1, stride))
    if mix:
        # Prefer windows around attack flows so a short replay shows both classes.
        attack_idx = np.flatnonzero(labels != "BENIGN")
        attack_starts = sorted(
            {max(0, min(len(feats) - seq, i - seq // 2)) for i in attack_idx[:: max(1, seq)]}
        )
        benign_starts = starts[:: max(1, len(starts) // max(1, len(attack_starts)))]
        starts = sorted(set(attack_starts) | set(benign_starts))
    for s in starts:
        win_labels = labels[s : s + seq]
        attack = [lab for lab in win_labels if lab != "BENIGN"]
        label = Counter(attack).most_common(1)[0][0] if attack else "BENIGN"
        yield feats[s : s + seq], label


def windows_like_training(
    path: Path, columns: list[str], seq: int, stride: int
) -> Iterator[tuple[np.ndarray, str]]:
    """Windows built the way the evaluation built them.

    Training never saw raw consecutive flows: each capture file was cleaned,
    deduplicated and stratified-sampled down to ``max_rows_per_file`` rows,
    then split contiguously (test = the last 15%). Replaying raw contiguous
    flows is therefore out of distribution for this model; this mode applies
    the same cleaning to one file and replays its test slice.
    """
    import yaml

    sys.path.insert(0, str(ROOT / "ml"))
    from src.preprocessing.clean import LabelTaxonomy, clean

    cfg = yaml.safe_load((ROOT / "ml" / "configs" / "default.yaml").read_text(encoding="utf-8"))
    frame = pd.read_csv(path, low_memory=False)
    frame.columns = [c.strip() for c in frame.columns]
    frame["source_file"] = path.name
    taxonomy = LabelTaxonomy.from_config(cfg["labels"])
    cleaned, _, _ = clean(
        frame,
        taxonomy,
        cfg["dataset"]["label_column"],
        int(cfg["seed"]),
        cfg["dataset"]["max_rows_per_file"],
    )
    test = cleaned.iloc[int(len(cleaned) * (1 - cfg["split"]["test"])) :]
    feats, labels = test[columns].to_numpy(dtype=np.float64), test["label"].to_numpy()
    normal = taxonomy.normal_key
    for s in range(0, len(feats) - seq + 1, stride):
        attack = [lab for lab in labels[s : s + seq] if lab != normal]
        yield feats[s : s + seq], (Counter(attack).most_common(1)[0][0] if attack else "normal")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--file", required=True, help="CSV name under data/raw/cicids2017")
    ap.add_argument("--windows", type=int, default=100, help="how many windows to send")
    ap.add_argument("--stride", type=int, default=30)
    ap.add_argument("--mix", action="store_true", help="interleave attack and benign windows")
    ap.add_argument(
        "--like-training",
        action="store_true",
        help="apply the training-time cleaning/sampling and replay the test slice",
    )
    ap.add_argument("--delay", type=float, default=0.0, help="seconds between requests")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    args = ap.parse_args(argv)

    manifest = load_manifest(ROOT / "ml" / "checkpoints")
    columns, seq = manifest["feature_columns"], int(manifest["sequence_length"])
    token = read_env_token(ROOT / ".env")
    path = ROOT / "data" / "raw" / "cicids2017" / args.file
    url = args.api.rstrip("/") + "/api/v1/detections"
    if not url.startswith(("http://", "https://")):
        raise SystemExit(f"--api must be an http(s) URL, got {args.api!r}")

    sent, anomalies, errors = 0, 0, 0
    by_type: Counter[str] = Counter()
    hits = 0
    source = (
        windows_like_training(path, columns, seq, args.stride)
        if args.like_training
        else windows_from_csv(path, columns, seq, args.stride, args.mix)
    )
    for window, label in source:
        if sent >= args.windows:
            break
        body = json.dumps({"window": window.tolist(), "label": label}).encode()
        req = urllib.request.Request(  # noqa: S310 - scheme checked above
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                out = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            errors += 1
            print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}", file=sys.stderr)
            if exc.code in (401, 503):
                return 1
            continue
        sent += 1
        anomalies += bool(out["is_anomaly"])
        predicted = out["attack_type"] or "normal"
        by_type[predicted] += 1
        hits += predicted == label
        print(
            f"{sent:4d}  label={label:<28} anomaly={out['is_anomaly']!s:<5} "
            f"type={out['attack_type'] or '-':<12} risk={out['risk_score']:.3f} {out['severity']}"
        )
        if args.delay:
            time.sleep(args.delay)

    print(f"\n{sent} windows scored, {anomalies} anomalies, {errors} errors")
    print("predicted:", dict(by_type))
    if args.like_training and sent:
        print(f"class matches ground truth on {hits}/{sent} windows ({hits / sent:.1%})")
    return 0 if sent else 1


if __name__ == "__main__":
    raise SystemExit(main())
