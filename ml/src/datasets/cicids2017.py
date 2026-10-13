"""CIC-IDS2017 loader.

The Kaggle mirror ``chethuhn/network-intrusion-dataset`` ships eight CSVs, one
per day of the capture week, each with 78 numeric flow features and a ``Label``
column. Two properties of the raw files drive the code below and are easy to
get wrong:

* Column names carry a **leading space** (``" Destination Port"``). They are
  stripped on load; otherwise every downstream selection by name silently
  misses.
* Files are **not** UTF-8 end to end. The ``Web Attack`` labels contain an
  en-dash that decoding as UTF-8 sometimes mangles. Loading falls back to
  latin-1 so the rows are read rather than dropped.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

# Monday first, so a contiguous split follows the capture week in order.
_PREFERRED_ORDER = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
)


class DatasetError(RuntimeError):
    """Raised when the raw dataset is missing or unusable."""


def discover(raw_dir: Path, files: list[str] | None = None) -> list[Path]:
    """Return the CSV files to load, in capture-week order.

    ``files`` is an optional allow-list of file names (not full paths). Unknown
    names are a hard error rather than a silent no-op, because a typo would
    otherwise train on fewer days than intended and never say so.
    """
    if not raw_dir.is_dir():
        raise DatasetError(
            f"raw dataset directory not found: {raw_dir}\n"
            "Run `python scripts/download_datasets.py --config ml/configs/default.yaml` first."
        )

    if files:
        selected = [raw_dir / name for name in files]
        missing = [str(p) for p in selected if not p.is_file()]
        if missing:
            raise DatasetError(f"configured files not found: {', '.join(missing)}")
        return selected

    found = sorted(raw_dir.rglob("*.csv"))
    if not found:
        raise DatasetError(f"no *.csv files under {raw_dir}")

    def sort_key(path: Path) -> tuple[int, str]:
        name = path.name.lower()
        for index, day in enumerate(_PREFERRED_ORDER):
            if name.startswith(day):
                return (index, name)
        return (len(_PREFERRED_ORDER), name)

    return sorted(found, key=sort_key)


def load_file(path: Path) -> pd.DataFrame:
    """Read one raw CSV, stripping the leading spaces from column names."""
    last_error: Exception | None = None
    for encoding in ("utf-8", "latin-1"):
        try:
            frame = pd.read_csv(
                path,
                low_memory=False,
                encoding=encoding,
                skipinitialspace=True,
            )
            break
        except (UnicodeDecodeError, pd.errors.ParserError) as exc:  # pragma: no cover - IO path
            last_error = exc
    else:  # pragma: no cover - IO path
        raise DatasetError(f"could not read {path}: {last_error}")

    frame.columns = [str(col).strip() for col in frame.columns]
    # The mirror occasionally ships a trailing unnamed index column.
    frame = frame.loc[:, [not str(col).startswith("Unnamed") for col in frame.columns]]
    frame["source_file"] = path.name
    return frame


def load(raw_dir: Path, files: list[str] | None = None) -> pd.DataFrame:
    """Load and concatenate every selected file, preserving capture order."""
    paths = discover(raw_dir, files)
    frames = [load_file(path) for path in paths]
    combined = pd.concat(frames, ignore_index=True, sort=False)
    if combined.empty:
        raise DatasetError("loaded dataset is empty")
    return combined


__all__ = ["DatasetError", "discover", "load", "load_file"]
