"""LSTM models for flow-sequence anomaly detection and attack classification.

Two models, trained independently:

* :class:`LSTMAutoencoder` is trained on **normal windows only** and scores a
  window by reconstruction error. It never needs attack labels, so it can adapt
  to a host's own traffic baseline.
* :class:`LSTMClassifier` maps a window to an attack class (including
  ``normal``) and supplies the ``attack_type`` and ``confidence`` fields.

They are deliberately separate rather than one multi-head network: an
autoencoder that has seen only normal data cannot be trained jointly with a
supervised head without leaking label information into the anomaly score.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import torch
from torch import nn


class LSTMAutoencoder(nn.Module):
    """Sequence-to-sequence LSTM autoencoder.

    The encoder reduces a window to a fixed latent vector; the decoder repeats
    that vector across the window and reconstructs it. The per-window anomaly
    score is the mean squared reconstruction error.
    """

    def __init__(
        self,
        n_features: int,
        hidden_size: int = 64,
        latent_size: int = 24,
        num_layers: int = 1,
        dropout: float = 0.1,
    ) -> None:
        super().__init__()
        self.n_features = n_features
        self.hidden_size = hidden_size
        self.latent_size = latent_size
        self.num_layers = num_layers
        recurrent_dropout = dropout if num_layers > 1 else 0.0

        self.encoder = nn.LSTM(
            input_size=n_features,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=recurrent_dropout,
        )
        self.to_latent = nn.Linear(hidden_size, latent_size)
        self.from_latent = nn.Linear(latent_size, hidden_size)
        self.decoder = nn.LSTM(
            input_size=hidden_size,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=recurrent_dropout,
        )
        self.output = nn.Linear(hidden_size, n_features)

    def encode(self, x: torch.Tensor) -> torch.Tensor:
        _, (hidden, _) = self.encoder(x)
        return self.to_latent(hidden[-1])

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        latent = self.encode(x)
        repeated = self.from_latent(latent).unsqueeze(1).repeat(1, x.size(1), 1)
        decoded, _ = self.decoder(repeated)
        return self.output(decoded)

    def reconstruction_error(self, x: torch.Tensor) -> torch.Tensor:
        """Mean squared error per window, shape ``(batch,)``."""
        with torch.no_grad():
            recon = self.forward(x)
            return torch.mean((recon - x) ** 2, dim=(1, 2))


class LSTMClassifier(nn.Module):
    """Many-to-one LSTM classifier over a flow window."""

    def __init__(
        self,
        n_features: int,
        n_classes: int,
        hidden_size: int = 64,
        num_layers: int = 1,
        dropout: float = 0.2,
    ) -> None:
        super().__init__()
        self.n_features = n_features
        self.n_classes = n_classes
        self.hidden_size = hidden_size
        self.num_layers = num_layers

        self.lstm = nn.LSTM(
            input_size=n_features,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )
        self.head = nn.Sequential(nn.Dropout(dropout), nn.Linear(hidden_size, n_classes))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        _, (hidden, _) = self.lstm(x)
        return self.head(hidden[-1])


def save_checkpoint(
    model: nn.Module,
    path: Path,
    metadata: dict[str, Any],
    extra_state: dict[str, Any] | None = None,
) -> None:
    """Persist weights plus everything needed to rebuild the module.

    ``metadata`` carries the constructor arguments; ``extra_state`` carries
    fitted companions (the scaler, class list, threshold). Keeping them in one
    file means an inference deployment cannot load weights without also loading
    the exact preprocessing they expect.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "state_dict": model.state_dict(),
        "metadata": metadata,
    }
    if extra_state:
        payload["extra_state"] = extra_state
    torch.save(payload, path)


def load_autoencoder(path: Path) -> tuple[LSTMAutoencoder, dict[str, Any]]:
    payload = torch.load(path, map_location="cpu", weights_only=False)
    meta = payload["metadata"]
    model = LSTMAutoencoder(
        n_features=meta["n_features"],
        hidden_size=meta["hidden_size"],
        latent_size=meta["latent_size"],
        num_layers=meta["num_layers"],
        dropout=meta.get("dropout", 0.0),
    )
    model.load_state_dict(payload["state_dict"])
    model.eval()
    return model, payload.get("extra_state", {})


def load_classifier(path: Path) -> tuple[LSTMClassifier, dict[str, Any]]:
    payload = torch.load(path, map_location="cpu", weights_only=False)
    meta = payload["metadata"]
    model = LSTMClassifier(
        n_features=meta["n_features"],
        n_classes=meta["n_classes"],
        hidden_size=meta["hidden_size"],
        num_layers=meta["num_layers"],
        dropout=meta.get("dropout", 0.0),
    )
    model.load_state_dict(payload["state_dict"])
    model.eval()
    return model, payload.get("extra_state", {})


__all__ = [
    "LSTMAutoencoder",
    "LSTMClassifier",
    "load_autoencoder",
    "load_classifier",
    "save_checkpoint",
]
