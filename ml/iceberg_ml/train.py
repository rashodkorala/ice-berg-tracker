"""Train one CNN with early stopping on a held-back slice of its own training chips."""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field

import numpy as np
import torch
from sklearn.model_selection import train_test_split
from torch import nn

from iceberg_ml.model import Classifier, Probability, Variant, channel_stats, dihedral

BATCH = 32
LR = 1e-3
MAX_EPOCHS = 100
PATIENCE = 12
STOP_SHARE = 0.15  # share of the training chips held back to decide when to stop


def device() -> torch.device:
    return torch.device("mps" if torch.backends.mps.is_available() else "cpu")


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def augment(x: torch.Tensor, gen: torch.Generator) -> torch.Tensor:
    ids = torch.randint(0, 8, (len(x),), generator=gen).to(x.device)
    out = torch.empty_like(x)
    for g in range(8):
        mask = ids == g
        if mask.any():
            out[mask] = dihedral(x[mask], g)
    return out


@dataclass
class Fit:
    model: Classifier
    best_epoch: int
    train_loss: list[float] = field(default_factory=list)
    stop_loss: list[float] = field(default_factory=list)


def predict(model: Probability, x: np.ndarray, dev: torch.device) -> np.ndarray:
    """Iceberg probability for each chip."""
    model.eval()
    out = []
    with torch.no_grad():
        for i in range(0, len(x), 256):
            batch = torch.from_numpy(x[i : i + 256]).to(dev)
            out.append(model(batch).cpu().numpy())
    return np.concatenate(out)


def fit(variant: Variant, x: np.ndarray, y: np.ndarray, seed: int) -> Fit:
    """Train on x, y. Normalisation comes from x; early stopping uses a stratified slice of it."""
    seed_everything(seed)
    dev = device()
    mean, std = channel_stats(x, variant.diff_channel)
    model = Classifier(variant, mean, std).to(dev)

    fit_idx, stop_idx = train_test_split(
        np.arange(len(y)), test_size=STOP_SHARE, stratify=y, random_state=seed
    )
    x_fit = torch.from_numpy(x[fit_idx]).to(dev)
    y_fit = torch.from_numpy(y[fit_idx]).float().to(dev)
    x_stop = torch.from_numpy(x[stop_idx]).to(dev)
    y_stop = torch.from_numpy(y[stop_idx]).float().to(dev)

    opt = torch.optim.Adam(model.parameters(), lr=LR)
    sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, factor=0.5, patience=5)
    loss_fn = nn.BCEWithLogitsLoss()
    gen = torch.Generator().manual_seed(seed)

    result = Fit(model=model, best_epoch=0)
    best_loss, best_state = float("inf"), None
    for epoch in range(1, MAX_EPOCHS + 1):
        model.train()
        order = torch.randperm(len(x_fit), generator=gen).to(dev)
        total = 0.0
        for i in range(0, len(order), BATCH):
            idx = order[i : i + BATCH]
            xb = augment(x_fit[idx], gen) if variant.augment else x_fit[idx]
            loss = loss_fn(model(xb), y_fit[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += loss.item() * len(idx)
        result.train_loss.append(total / len(order))

        model.eval()
        with torch.no_grad():
            stop_loss = loss_fn(model(x_stop), y_stop).item()
        result.stop_loss.append(stop_loss)
        sched.step(stop_loss)

        if stop_loss < best_loss:
            best_loss, best_state, result.best_epoch = stop_loss, copy.deepcopy(
                model.state_dict()
            ), epoch
        elif epoch - result.best_epoch >= PATIENCE:
            break

    model.load_state_dict(best_state)
    return result
