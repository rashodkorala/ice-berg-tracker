"""The CNN, its variants, and the wrapper that takes raw decibel chips.

The wrapper holds the normalisation constants as buffers, so they export inside the ONNX graph
and the API passes raw decibels straight in.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import torch
from torch import nn

WIDTHS = (32, 64, 128, 128)


@dataclass(frozen=True)
class Variant:
    name: str
    label: str
    blocks: int
    dropout: float
    augment: bool
    diff_channel: bool
    tta: bool = False  # average the probability over all 8 flips and rotations at prediction time

    @property
    def in_channels(self) -> int:
        return 3 if self.diff_channel else 2

    def to_dict(self) -> dict:
        return asdict(self)


VARIANTS = (
    Variant("3block", "3 conv blocks, no dropout, no augmentation", 3, 0.0, False, False),
    Variant("4block-dropout", "4 conv blocks, dropout", 4, 0.3, False, False),
    Variant(
        "4block-dropout-aug", "4 conv blocks, dropout, flips and rotations", 4, 0.3, True, False
    ),
    Variant(
        "4block-dropout-aug-diff",
        "4 conv blocks, dropout, flips and rotations, HH minus HV channel",
        4,
        0.3,
        True,
        True,
    ),
    Variant(
        "4block-dropout-aug-tta",
        "4 conv blocks, dropout, flips and rotations, averaged over 8 views when predicting",
        4,
        0.3,
        True,
        False,
        True,
    ),
    Variant(
        "4block-dropout-aug-diff-tta",
        "4 conv blocks, dropout, flips and rotations, HH minus HV channel, averaged over 8 views",
        4,
        0.3,
        True,
        True,
        True,
    ),
)
VARIANTS_BY_NAME = {v.name: v for v in VARIANTS}


def dihedral(x: torch.Tensor, g: int) -> torch.Tensor:
    """One of the 8 flips and 90 degree rotations of a batch of square chips."""
    x = torch.rot90(x, g % 4, dims=(2, 3))
    return torch.flip(x, dims=(3,)) if g >= 4 else x


def add_channels(x: torch.Tensor | np.ndarray, diff_channel: bool):
    """Append HH minus HV as a third channel when the variant uses it."""
    if not diff_channel:
        return x
    if isinstance(x, np.ndarray):
        return np.concatenate([x, x[:, :1] - x[:, 1:2]], axis=1)
    return torch.cat([x, x[:, :1] - x[:, 1:2]], dim=1)


def channel_stats(x: np.ndarray, diff_channel: bool) -> tuple[np.ndarray, np.ndarray]:
    """Per-channel mean and standard deviation over every pixel of the given chips."""
    x = add_channels(x, diff_channel)
    return x.mean(axis=(0, 2, 3)), x.std(axis=(0, 2, 3))


class Net(nn.Module):
    def __init__(self, in_channels: int, blocks: int, dropout: float):
        super().__init__()
        layers: list[nn.Module] = []
        side, prev = 75, in_channels
        for width in WIDTHS[:blocks]:
            layers += [
                nn.Conv2d(prev, width, 3, padding=1),
                nn.BatchNorm2d(width),
                nn.ReLU(),
                nn.MaxPool2d(2),
            ]
            side, prev = side // 2, width
        self.features = nn.Sequential(*layers)
        self.head = nn.Sequential(
            nn.Flatten(),
            nn.Dropout(dropout),
            nn.Linear(prev * side * side, 64),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(64, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.head(self.features(x)).squeeze(1)


class Classifier(nn.Module):
    """Raw decibel chips (n, 2, 75, 75) in, iceberg logits (n,) out."""

    def __init__(self, variant: Variant, mean: np.ndarray, std: np.ndarray):
        super().__init__()
        self.diff_channel = variant.diff_channel
        shape = (1, variant.in_channels, 1, 1)
        self.register_buffer("mean", torch.tensor(mean, dtype=torch.float32).view(shape))
        self.register_buffer("std", torch.tensor(std, dtype=torch.float32).view(shape))
        self.net = Net(variant.in_channels, variant.blocks, variant.dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = add_channels(x, self.diff_channel)
        return self.net((x - self.mean) / self.std)


class Probability(nn.Module):
    """What ships in the ONNX file: raw decibels in, iceberg probability out."""

    def __init__(self, classifier: Classifier, tta: bool):
        super().__init__()
        self.classifier = classifier
        self.views = range(8) if tta else range(1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        probs = [torch.sigmoid(self.classifier(dihedral(x, g))) for g in self.views]
        return torch.stack(probs).mean(dim=0)
