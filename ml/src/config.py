"""Configuration loading, path resolution and reproducibility helpers.

The training pipeline is driven by a single YAML file (``ml/configs/*.yaml``).
This module is the only place that knows where the repository root is, so every
script resolves paths the same way regardless of the working directory it is
launched from.
"""

from __future__ import annotations

import os
import random
from pathlib import Path
from typing import Any

import numpy as np
import yaml

# ml/src/config.py -> parents[2] is the repository root.
REPO_ROOT = Path(__file__).resolve().parents[2]


class ConfigError(ValueError):
    """Raised when a configuration file is missing or malformed."""


def load_config(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Load and validate a YAML experiment configuration.

    Relative paths inside the file are *not* rewritten here; call
    :func:`resolve` so the raw config stays portable.
    """
    config_path = Path(path)
    if not config_path.is_absolute():
        config_path = REPO_ROOT / config_path
    if not config_path.is_file():
        raise ConfigError(f"configuration file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)

    if not isinstance(data, dict):
        raise ConfigError(f"{config_path} must contain a YAML mapping at the top level")

    for required in ("dataset", "features", "split", "labels", "model"):
        if required not in data:
            raise ConfigError(f"{config_path} is missing required section '{required}'")

    data["_config_path"] = str(config_path)
    data["_config_dir"] = str(config_path.parent)
    return data


def resolve(path: str | os.PathLike[str]) -> Path:
    """Resolve a config-relative path against the repository root."""
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    return REPO_ROOT / candidate


def ensure_dir(path: str | os.PathLike[str]) -> Path:
    """Create a directory (including parents) and return it."""
    directory = resolve(path)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def set_seed(seed: int) -> None:
    """Seed every RNG that affects training.

    Torch's ``use_deterministic_algorithms`` is deliberately not enabled: the
    CUDA-only cuDNN flags are irrelevant here and the strict mode raises on
    several otherwise-fine CPU ops. Seeding the RNGs makes runs on this machine
    reproducible, which is what an academic result needs.
    """
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed)

    import torch

    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


__all__ = ["REPO_ROOT", "ConfigError", "ensure_dir", "load_config", "resolve", "set_seed"]
