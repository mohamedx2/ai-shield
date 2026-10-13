"""Training loops for the autoencoder and the classifier.

Shared shape: iterate epochs, track validation loss, keep the best weights, and
stop early. The best-epoch weights are restored before returning, so a returned
model is never the overfit last epoch.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from src.models.lstm import LSTMAutoencoder, LSTMClassifier


@dataclass
class TrainHistory:
    """Per-epoch losses plus the best epoch, for the experiment report."""

    epochs: list[dict[str, float]] = field(default_factory=list)
    best_epoch: int = 0
    best_val_loss: float = float("inf")

    def as_dict(self) -> dict[str, Any]:
        return {
            "epochs": self.epochs,
            "best_epoch": self.best_epoch,
            "best_val_loss": self.best_val_loss,
        }


def _loader(
    sequences: np.ndarray,
    batch_size: int,
    shuffle: bool,
    seed: int,
    classes: np.ndarray | None = None,
) -> DataLoader:
    inputs = torch.from_numpy(np.ascontiguousarray(sequences)).float()
    tensors: tuple[torch.Tensor, ...] = (inputs,)
    if classes is not None:
        tensors = (inputs, torch.from_numpy(np.ascontiguousarray(classes)).long())
    dataset = TensorDataset(*tensors)
    generator = torch.Generator().manual_seed(seed)
    return DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=shuffle,
        generator=generator,
        drop_last=False,
    )


def _class_weights(class_ids: np.ndarray, n_classes: int) -> torch.Tensor:
    """Inverse-frequency weights so the rare attack classes are not ignored."""
    counts = np.bincount(class_ids, minlength=n_classes).astype(np.float64)
    counts[counts == 0] = 1.0
    weights = counts.sum() / (n_classes * counts)
    return torch.tensor(weights, dtype=torch.float32)


def train_autoencoder(
    normal_sequences: np.ndarray,
    val_sequences: np.ndarray,
    cfg: dict[str, Any],
    seed: int,
) -> tuple[LSTMAutoencoder, TrainHistory]:
    """Train the autoencoder on normal windows only.

    Passing attack windows to this function would make the model reconstruct
    attacks, which is precisely what it must fail to do.
    """
    torch.manual_seed(seed)
    n_features = int(normal_sequences.shape[-1])
    model = LSTMAutoencoder(
        n_features=n_features,
        hidden_size=int(cfg["hidden_size"]),
        latent_size=int(cfg["latent_size"]),
        num_layers=int(cfg["num_layers"]),
        dropout=float(cfg["dropout"]),
    )
    optimiser = torch.optim.Adam(model.parameters(), lr=float(cfg["learning_rate"]))
    criterion = nn.MSELoss()
    grad_clip = float(cfg.get("grad_clip", 5.0))

    train_loader = _loader(normal_sequences, int(cfg["batch_size"]), True, seed)
    val_loader = _loader(val_sequences, int(cfg["batch_size"]), False, seed)

    history = TrainHistory()
    best_state: dict[str, torch.Tensor] | None = None
    patience = int(cfg["patience"])
    stale = 0

    for epoch in range(int(cfg["epochs"])):
        model.train()
        running = 0.0
        for (batch,) in train_loader:
            optimiser.zero_grad()
            recon = model(batch)
            loss = criterion(recon, batch)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
            optimiser.step()
            running += float(loss.item()) * batch.size(0)
        train_loss = running / max(len(train_loader.dataset), 1)  # type: ignore[arg-type]

        val_loss = _autoencoder_val_loss(model, val_loader, criterion)
        history.epochs.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})

        if val_loss < history.best_val_loss - 1e-6:
            history.best_val_loss = val_loss
            history.best_epoch = epoch
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            stale = 0
        else:
            stale += 1
            if stale >= patience:
                break

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    return model, history


def _autoencoder_val_loss(
    model: LSTMAutoencoder, loader: DataLoader, criterion: nn.Module
) -> float:
    model.eval()
    total = 0.0
    with torch.no_grad():
        for (batch,) in loader:
            recon = model(batch)
            total += float(criterion(recon, batch).item()) * batch.size(0)
    return total / max(len(loader.dataset), 1)  # type: ignore[arg-type]


def train_classifier(
    train_sequences: np.ndarray,
    train_classes: np.ndarray,
    val_sequences: np.ndarray,
    val_classes: np.ndarray,
    cfg: dict[str, Any],
    n_classes: int,
    seed: int,
) -> tuple[LSTMClassifier, TrainHistory]:
    """Train the attack classifier with optional inverse-frequency weighting."""
    torch.manual_seed(seed)
    n_features = int(train_sequences.shape[-1])
    model = LSTMClassifier(
        n_features=n_features,
        n_classes=n_classes,
        hidden_size=int(cfg["hidden_size"]),
        num_layers=int(cfg["num_layers"]),
        dropout=float(cfg["dropout"]),
    )
    optimiser = torch.optim.Adam(model.parameters(), lr=float(cfg["learning_rate"]))
    weight = _class_weights(train_classes, n_classes) if cfg.get("class_weight", True) else None
    criterion = nn.CrossEntropyLoss(weight=weight)
    grad_clip = float(cfg.get("grad_clip", 5.0))

    train_loader = _loader(train_sequences, int(cfg["batch_size"]), True, seed, train_classes)
    val_loader = _loader(val_sequences, int(cfg["batch_size"]), False, seed, val_classes)

    history = TrainHistory()
    best_state: dict[str, torch.Tensor] | None = None
    patience = int(cfg["patience"])
    stale = 0

    for epoch in range(int(cfg["epochs"])):
        model.train()
        for batch_x, batch_y in train_loader:
            optimiser.zero_grad()
            logits = model(batch_x)
            loss = criterion(logits, batch_y)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
            optimiser.step()

        train_loss = _classifier_loss(model, train_loader, criterion)
        val_loss = _classifier_loss(model, val_loader, criterion)
        history.epochs.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})

        if val_loss < history.best_val_loss - 1e-6:
            history.best_val_loss = val_loss
            history.best_epoch = epoch
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            stale = 0
        else:
            stale += 1
            if stale >= patience:
                break

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    return model, history


def _classifier_loss(model: LSTMClassifier, loader: DataLoader, criterion: nn.Module) -> float:
    model.eval()
    total = 0.0
    count = 0
    with torch.no_grad():
        for batch_x, batch_y in loader:
            logits = model(batch_x)
            total += float(criterion(logits, batch_y).item()) * batch_x.size(0)
            count += batch_x.size(0)
    return total / max(count, 1)


__all__ = [
    "TrainHistory",
    "train_autoencoder",
    "train_classifier",
]
