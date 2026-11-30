"""Scaling and sliding-window sequence construction.

Two contracts matter downstream and are fixed here:

* The scaler is fit on the **training split only**. Fitting on the full frame
  leaks test-set statistics into training and quietly inflates every metric.
* Windows never straddle a split boundary, because splits are contiguous and
  windows are built per split.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.preprocessing import MinMaxScaler, RobustScaler, StandardScaler


class FeatureError(ValueError):
    """Raised when feature construction is given inconsistent inputs."""


def _make_scaler(kind: str) -> Any:
    if kind == "standard":
        return StandardScaler()
    if kind == "robust":
        return RobustScaler()
    if kind == "minmax":
        return MinMaxScaler()
    raise FeatureError(f"unknown scaler '{kind}' (expected standard|robust|minmax)")


@dataclass
class FlowScaler:
    """Quantile-clipped scaler fitted on training flows.

    Clipping before scaling is not cosmetic: CIC-IDS flow-duration and byte
    counters span six orders of magnitude, and without clipping a handful of
    extreme values dominate the autoencoder's reconstruction loss.
    """

    scaler: Any
    clip_low: np.ndarray
    clip_high: np.ndarray
    feature_names: list[str]

    @classmethod
    def fit(
        cls,
        features: pd.DataFrame,
        kind: str,
        clip_quantile: float,
    ) -> FlowScaler:
        values = features.to_numpy(dtype=np.float64)
        low = np.quantile(values, 1.0 - clip_quantile, axis=0)
        high = np.quantile(values, clip_quantile, axis=0)
        clipped = np.clip(values, low, high)
        scaler = _make_scaler(kind)
        scaler.fit(clipped)
        return cls(
            scaler=scaler,
            clip_low=low,
            clip_high=high,
            feature_names=list(features.columns),
        )

    def transform(self, features: pd.DataFrame) -> np.ndarray:
        if list(features.columns) != self.feature_names:
            raise FeatureError("feature columns changed between fit and transform")
        values = features.to_numpy(dtype=np.float64)
        clipped = np.clip(values, self.clip_low, self.clip_high)
        return np.asarray(self.scaler.transform(clipped), dtype=np.float32)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: Path) -> FlowScaler:
        loaded = joblib.load(path)
        if not isinstance(loaded, cls):
            raise FeatureError(f"{path} does not contain a FlowScaler")
        return loaded


def contiguous_split(
    frame: pd.DataFrame,
    split_cfg: dict[str, float],
    group_column: str = "source_file",
    label_column: str = "label",
) -> dict[str, pd.DataFrame]:
    """Split into train/val/test with every class present in every split.

    Three properties are wanted at once, and the naive options cannot give all
    three:

    * **No window leakage.** A random row-level split lets the same flow appear
      in a training window and a test window, which inflates every metric.
    * **Temporal structure preserved.** Splits stay contiguous, not shuffled, so
      a window is still a real sequence of consecutive flows.
    * **No class-degenerate split.** A single global or per-file cut can put
      every attack of a class on one side of the boundary; for rare classes that
      leaves the test set with none of them and an F1 that means nothing.

    The compromise is to cut **within each contiguous run of one label**: a
    benign stretch is split 70/15/15, and so is each attack burst. Fragments are
    rejoined per split in file order, and windows are built only afterwards.
    """
    total = sum(split_cfg.values())
    if abs(total - 1.0) > 1e-6:
        raise FeatureError(f"split fractions must sum to 1.0, got {total}")

    train, val, test = [], [], []
    groups = (
        frame.groupby(group_column, sort=False)
        if group_column in frame.columns
        else [(None, frame)]
    )

    for _, group in groups:
        ordered = group.reset_index(drop=True)
        run_ids = (ordered[label_column] != ordered[label_column].shift()).cumsum()
        for _, run in ordered.groupby(run_ids, sort=False):
            n = len(run)
            if n < 3:
                train.append(run)
                continue
            n_train = int(n * split_cfg["train"])
            n_val = int(n * split_cfg["val"])
            if n_train == 0:
                train.append(run)
                continue
            train.append(run.iloc[:n_train])
            if n_val > 0:
                val.append(run.iloc[n_train : n_train + n_val])
            remainder = run.iloc[n_train + n_val :]
            if len(remainder) > 0:
                test.append(remainder)

    def _concat(parts: list[pd.DataFrame]) -> pd.DataFrame:
        if not parts:
            return frame.iloc[0:0].copy()
        return pd.concat(parts, ignore_index=True)

    return {"train": _concat(train), "val": _concat(val), "test": _concat(test)}


def select_features(
    frame: pd.DataFrame,
    feature_columns: list[str],
    *,
    min_unique: int = 2,
    min_std: float = 1e-12,
    max_mode_fraction: float = 0.999,
) -> tuple[list[str], dict[str, str]]:
    """Drop features that cannot carry signal, returning ``(kept, dropped)``.

    This runs on the **training split only**, so the decision is part of the
    model rather than a peek at held-out data.

    CIC-IDS2017 ships features that are constant or all-zero on a given capture
    (for example the "Bulk" averages) and at least one exact duplicate column
    ("Fwd Header Length" beside its ".1" copy). A zero-variance input cannot
    separate normal from attack, so keeping it only dilutes the autoencoder's
    input and lengthens every sequence without adding information.
    """
    numeric = frame[feature_columns]
    duplicates = set(numeric.T.duplicated().loc[lambda dup: dup].index.tolist())
    kept: list[str] = []
    dropped: dict[str, str] = {}
    for column in feature_columns:
        series = numeric[column]
        if column in duplicates:
            dropped[column] = "duplicate"
            continue
        if series.nunique(dropna=True) < min_unique:
            dropped[column] = "constant"
            continue
        if float(series.std(ddof=0)) < min_std:
            dropped[column] = "zero-variance"
            continue
        mode = series.value_counts(normalize=True)
        if len(mode) > 0 and float(mode.iloc[0]) >= max_mode_fraction:
            dropped[column] = "near-constant"
            continue
        kept.append(column)
    return kept, dropped


@dataclass
class WindowSet:
    """A batch of fixed-length sequences with their labels."""

    sequences: np.ndarray  # (M, T, F) float32
    is_attack: np.ndarray  # (M,) bool
    class_ids: np.ndarray  # (M,) int64, index into class_names

    def __len__(self) -> int:
        return int(self.sequences.shape[0])


def build_windows(
    scaled: np.ndarray,
    is_attack: np.ndarray,
    class_ids: np.ndarray,
    class_names: tuple[str, ...],
    length: int,
    stride: int,
) -> WindowSet:
    """Slide a window over a split's flows.

    A window is anomalous if **any** flow in it is an attack, and its classifier
    target is the most common attack class inside it. Requiring a majority would
    let a single-scan-flow window be labelled normal, which is the opposite of
    what an intrusion detector is for.
    """
    n_rows = scaled.shape[0]
    if n_rows < length:
        empty = np.empty((0, length, scaled.shape[1]), dtype=np.float32)
        return WindowSet(empty, np.zeros(0, dtype=bool), np.zeros(0, dtype=np.int64))

    starts = range(0, n_rows - length + 1, stride)
    sequences, window_attack, window_class = [], [], []
    normal_id = class_names.index("normal")

    for start in starts:
        stop = start + length
        window_slice = scaled[start:stop]
        window_attack_flags = is_attack[start:stop]
        attack = bool(window_attack_flags.any())
        if attack:
            labels = class_ids[start:stop][window_attack_flags]
            values, counts = np.unique(labels, return_counts=True)
            target = int(values[int(np.argmax(counts))])
        else:
            target = normal_id
        sequences.append(window_slice)
        window_attack.append(attack)
        window_class.append(target)

    return WindowSet(
        sequences=np.stack(sequences).astype(np.float32),
        is_attack=np.asarray(window_attack, dtype=bool),
        class_ids=np.asarray(window_class, dtype=np.int64),
    )


__all__ = [
    "FeatureError",
    "FlowScaler",
    "WindowSet",
    "build_windows",
    "contiguous_split",
    "select_features",
]
