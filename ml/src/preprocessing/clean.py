"""CIC-IDS2017 cleaning and label canonicalisation.

Real CIC-IDS2017 is not clean. It contains infinite values in the rate columns
(``Flow Bytes/s`` divides by a zero duration), duplicate rows across the capture
week, and a label vocabulary that varies in case and dash character between
mirrors. Each of those is handled explicitly and the decisions are reported
rather than applied silently, because a preprocessing step nobody can see is a
preprocessing step nobody can trust.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

# Every dash variant folding to "-". U+FFFD is included because this Kaggle
# mirror stores "Web Attack <en-dash> Brute Force" with the en-dash already
# replaced by a literal replacement character, so those 2,180 rows would
# otherwise look like an unknown label and be dropped.
_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\ufffd"), "-")
_WHITESPACE = re.compile(r"\s+")


class LabelError(ValueError):
    """Raised when the configured label taxonomy is inconsistent."""


def normalise_label(value: Any) -> str:
    """Fold a raw label to a stable comparison key.

    Case, surrounding space, internal whitespace and every dash variant collapse
    to one form. ``"Web Attack - Brute Force"`` and ``"WebAttack-BruteForce"``
    therefore compare equal without hand-listing each spelling.
    """
    text = "" if value is None else str(value)
    text = text.translate(_DASHES)
    text = _WHITESPACE.sub(" ", text).strip().lower()
    return text


@dataclass(frozen=True)
class LabelTaxonomy:
    """Maps raw CIC-IDS labels onto the canonical attack classes."""

    raw_to_class: dict[str, str]
    normal_key: str
    class_names: tuple[str, ...]

    @classmethod
    def from_config(cls, labels_cfg: dict[str, Any]) -> LabelTaxonomy:
        normal_raw = labels_cfg.get("normal", [])
        classes_raw = labels_cfg.get("classes", {})
        if not normal_raw:
            raise LabelError("labels.normal must list at least one raw label")
        if not classes_raw:
            raise LabelError("labels.classes must define at least one class")

        # The canonical normal class is the fixed name "normal", not the raw
        # label ("BENIGN"). Downstream code indexes classes by name, and using
        # the raw spelling here made every normal row a KeyError.
        normal_key = "normal"
        mapping: dict[str, str] = {normalise_label(raw): normal_key for raw in normal_raw}

        for class_name, raw_labels in classes_raw.items():
            if not raw_labels:
                raise LabelError(f"labels.classes.{class_name} is empty")
            for raw in raw_labels:
                key = normalise_label(raw)
                if key in mapping and mapping[key] != class_name:
                    raise LabelError(f"label '{raw}' is assigned to two classes")
                mapping[key] = class_name

        return cls(
            raw_to_class=mapping,
            normal_key=normal_key,
            class_names=tuple(str(name) for name in classes_raw),
        )

    def canonical(self, raw: Any) -> str | None:
        """Return the canonical class for a raw label, or ``None`` if unknown."""
        return self.raw_to_class.get(normalise_label(raw))


@dataclass
class CleaningReport:
    """Everything the cleaning step decided, surfaced instead of hidden."""

    rows_in: int = 0
    rows_out: int = 0
    dropped_non_numeric: int = 0
    dropped_non_finite: int = 0
    dropped_duplicates: int = 0
    dropped_unknown_label: int = 0
    duplicate_columns: list[str] = field(default_factory=list)
    unknown_labels: dict[str, int] = field(default_factory=dict)
    class_counts: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "rows_in": self.rows_in,
            "rows_out": self.rows_out,
            "dropped_non_numeric": self.dropped_non_numeric,
            "dropped_non_finite": self.dropped_non_finite,
            "dropped_duplicates": self.dropped_duplicates,
            "dropped_unknown_label": self.dropped_unknown_label,
            "duplicate_columns": self.duplicate_columns,
            "unknown_labels": self.unknown_labels,
            "class_counts": self.class_counts,
        }


def cap_rows(frame: pd.DataFrame, cap: int | None, seed: int) -> pd.DataFrame:
    """Down-sample to ``cap`` rows, stratified by label.

    A plain head() or random() sample would cut the rare classes first
    (Infiltration is under 1% of the data), which is exactly the class a
    detector most needs. Proportional sampling keeps every class represented.
    """
    if cap is None or len(frame) <= cap:
        return frame

    shares = frame["label"].value_counts(normalize=True)
    parts = []
    for label, share in shares.items():
        group = frame[frame["label"] == label]
        take = max(1, math.ceil(cap * float(share)))
        take = min(take, len(group))
        parts.append(group.sample(n=take, random_state=seed))
    capped = pd.concat(parts)
    # Restore the original row order. Sampling per class scrambles it, and a
    # scrambled frame makes every sliding window a random mix of labels, which
    # destroys the temporal structure the sequence model exists to learn.
    return capped.sort_index(kind="stable").reset_index(drop=True)


def clean(
    frame: pd.DataFrame,
    taxonomy: LabelTaxonomy,
    label_column: str,
    seed: int,
    max_rows_per_file: int | None = None,
) -> tuple[pd.DataFrame, list[str], CleaningReport]:
    """Clean raw flows and return ``(frame, feature_columns, report)``.

    The returned frame carries the numeric feature columns plus ``label``
    (canonical class or the normal key), ``is_attack`` (bool) and
    ``source_file`` (preserved so the split can stay per-file).
    """
    report = CleaningReport(rows_in=len(frame))
    if label_column not in frame.columns:
        raise LabelError(
            f"label column '{label_column}' not present; columns={list(frame.columns)[:10]}"
        )

    work = frame.copy()
    work["__raw_label"] = work[label_column]
    work[label_column] = work[label_column].map(taxonomy.canonical)

    unknown = work.loc[work[label_column].isna(), "__raw_label"]
    report.unknown_labels = {str(k): int(v) for k, v in unknown.value_counts().head(20).items()}
    report.dropped_unknown_label = int(work[label_column].isna().sum())
    work = work.loc[work[label_column].notna()].copy()

    work["is_attack"] = work[label_column] != taxonomy.normal_key
    work["label"] = work[label_column]
    work = work.drop(columns=[label_column, "__raw_label"])

    reserved = {"label", "is_attack", "source_file"}
    candidate_features = [col for col in work.columns if col not in reserved]

    numeric_features: list[str] = []
    for col in candidate_features:
        coerced = pd.to_numeric(work[col], errors="coerce")
        if coerced.notna().sum() == 0:
            report.dropped_non_numeric += 1
            continue
        work[col] = coerced
        numeric_features.append(col)

    before = len(work)
    work = work.replace([np.inf, -np.inf], np.nan)
    work = work.dropna(subset=numeric_features)
    report.dropped_non_finite = before - len(work)

    feature_frame = work[numeric_features]
    dup_mask = feature_frame.duplicated().to_numpy()
    report.dropped_duplicates = int(dup_mask.sum())
    work = work.loc[~dup_mask].reset_index(drop=True)

    # Cap per capture file, not over the whole frame: a global cap would take a
    # flat slice of one week's mix and could starve a whole day. Per-file keeps
    # every day's composition intact.
    if max_rows_per_file is not None:
        if "source_file" in work.columns:
            work = pd.concat(
                [
                    cap_rows(group, max_rows_per_file, seed)
                    for _, group in work.groupby("source_file", sort=False)
                ],
                ignore_index=True,
            )
        else:
            work = cap_rows(work, max_rows_per_file, seed)

    report.rows_out = len(work)
    report.class_counts = {str(k): int(v) for k, v in work["label"].value_counts().items()}
    return work, numeric_features, report


__all__ = [
    "CleaningReport",
    "LabelError",
    "LabelTaxonomy",
    "cap_rows",
    "clean",
    "normalise_label",
]
