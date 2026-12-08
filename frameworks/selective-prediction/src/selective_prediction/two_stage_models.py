"""Optional Chronos and PyTorch models for the Two-Stage method."""

from __future__ import annotations

import copy
import math

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from .two_stage import supported_reliability_variants


class ChronosPrimary:
    """Pinned Chronos probabilistic forecaster for directional M1 signals."""

    def __init__(self, source: dict, device: str = "cpu"):
        try:
            from chronos import ChronosPipeline
        except ImportError as error:
            raise RuntimeError(
                "Install the optional Chronos runtime with `uv sync --locked --extra two-stage`"
            ) from error
        self.samples = int(source["samples"])
        self.source = source
        self.device = device
        revision = source["revision"]
        if source["kind"] == "approved_fine_tuned" and revision == "local":
            revision = None
        self.pipeline = ChronosPipeline.from_pretrained(
            source.get("load_target", source["model_id"]),
            revision=revision,
            device_map=device,
            dtype=torch.float32,
        )

    def probabilities(
        self,
        windows: np.ndarray,
        start_prices: np.ndarray,
        horizon: int,
        movement_threshold: float,
        batch_size: int = 16,
    ) -> tuple[np.ndarray, np.ndarray]:
        if batch_size < 1 or horizon < 1:
            raise ValueError("batch_size and horizon must be positive")
        up_probabilities: list[float] = []
        down_probabilities: list[float] = []
        for offset in range(0, len(windows), batch_size):
            batch_windows = windows[offset : offset + batch_size]
            batch_starts = start_prices[offset : offset + batch_size]
            context = torch.as_tensor(batch_windows, dtype=torch.float32)
            forecast = self.pipeline.predict(
                context,
                prediction_length=horizon,
                num_samples=self.samples,
            )
            endpoints = forecast[:, :, -1].detach().float().cpu().numpy()
            returns = endpoints / batch_starts[:, None] - 1.0
            up_probabilities.extend(
                (returns > movement_threshold).mean(axis=1).tolist()
            )
            down_probabilities.extend(
                (returns < -movement_threshold).mean(axis=1).tolist()
            )
        return (
            np.asarray(up_probabilities, dtype=np.float32),
            np.asarray(down_probabilities, dtype=np.float32),
        )


class RevIN(nn.Module):
    """Instance normalization with learnable affine scale and shift."""

    def __init__(self, eps: float = 1e-5):
        super().__init__()
        self.eps = eps
        self.weight = nn.Parameter(torch.ones(1, 1, 1))
        self.bias = nn.Parameter(torch.zeros(1, 1, 1))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        mean = x.mean(dim=1, keepdim=True).detach()
        std = torch.sqrt(x.var(dim=1, keepdim=True, unbiased=False) + self.eps).detach()
        return ((x - mean) / std) * self.weight + self.bias


def _sinusoidal_positions(length: int, width: int) -> torch.Tensor:
    position = torch.arange(length, dtype=torch.float32).unsqueeze(1)
    scale = torch.exp(
        torch.arange(0, width, 2, dtype=torch.float32) * (-math.log(10000.0) / width)
    )
    encoding = torch.zeros(length, width)
    encoding[:, 0::2] = torch.sin(position * scale)
    encoding[:, 1::2] = torch.cos(position * scale[: encoding[:, 1::2].shape[1]])
    return encoding


class ReliabilityEstimator(nn.Module):
    """CNN–Transformer that estimates whether one frozen M1 signal is correct."""

    def __init__(
        self,
        lookback: int = 90,
        conv_channels: int = 64,
        conv_kernel_size: int = 5,
        transformer_layers: int = 2,
        attention_heads: int = 4,
        dropout: float = 0.1,
        hidden_dim: int = 128,
        use_revin: bool = False,
        learned_pe: bool = False,
    ):
        super().__init__()
        self.revin = RevIN() if use_revin else nn.Identity()
        self.conv = nn.Sequential(
            nn.Conv1d(1, conv_channels, conv_kernel_size, padding="same"),
            nn.GELU(),
            nn.Conv1d(conv_channels, conv_channels, conv_kernel_size, padding="same"),
            nn.GELU(),
            nn.Dropout(dropout),
        )
        positions = _sinusoidal_positions(lookback, conv_channels).unsqueeze(0)
        if learned_pe:
            self.position = nn.Parameter(positions)
        else:
            self.register_buffer("position", positions, persistent=True)
        layer = nn.TransformerEncoderLayer(
            d_model=conv_channels,
            nhead=attention_heads,
            dim_feedforward=4 * conv_channels,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.encoder = nn.TransformerEncoder(layer, num_layers=transformer_layers)
        self.head = nn.Sequential(
            nn.Linear(2 * conv_channels, hidden_dim),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        if x.ndim != 2:
            raise ValueError("reliability inputs must have shape [batch, lookback]")
        x = self.revin(x.unsqueeze(-1)).transpose(1, 2)
        x = self.conv(x).transpose(1, 2)
        x = self.encoder(x + self.position[:, : x.shape[1]])
        pooled = torch.cat([x.mean(dim=1), x.max(dim=1).values], dim=-1)
        return self.head(pooled).squeeze(-1)


def make_reliability_model(variant: str, **kwargs) -> ReliabilityEstimator:
    if variant not in supported_reliability_variants():
        raise ValueError(f"Unknown reliability variant: {variant}")
    return ReliabilityEstimator(
        use_revin=variant != "baseline",
        learned_pe=variant == "revin_learned_pe",
        **kwargs,
    )


def fit_reliability_model(
    x_train: np.ndarray,
    y_train: np.ndarray,
    x_validation: np.ndarray,
    y_validation: np.ndarray,
    *,
    variant: str,
    lookback: int,
    model_config: dict,
    seed: int,
    device: str,
) -> tuple[ReliabilityEstimator, int]:
    """Fit one direction/variant using only its train and early-stop blocks."""
    if len(x_train) == 0 or len(x_validation) == 0:
        raise ValueError("M2 training and model-validation samples must be nonempty")
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    model = make_reliability_model(
        variant,
        lookback=lookback,
        conv_channels=int(model_config["conv_channels"]),
        conv_kernel_size=int(model_config["conv_kernel_size"]),
        transformer_layers=int(model_config["transformer_layers"]),
        attention_heads=int(model_config["attention_heads"]),
        dropout=float(model_config["dropout"]),
        hidden_dim=int(model_config["hidden_dim"]),
    ).to(device)
    generator = torch.Generator().manual_seed(seed)
    loader = DataLoader(
        TensorDataset(
            torch.from_numpy(x_train).float(), torch.from_numpy(y_train).float()
        ),
        batch_size=int(model_config["batch_size"]),
        shuffle=True,
        generator=generator,
    )
    x_validation_tensor = torch.from_numpy(x_validation).float().to(device)
    y_validation_tensor = torch.from_numpy(y_validation).float().to(device)
    loss_function = nn.BCEWithLogitsLoss()
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=float(model_config["learning_rate"])
    )
    best_loss = float("inf")
    best_epoch = 0
    best_state = None
    bad_epochs = 0
    for epoch in range(1, int(model_config["epochs"]) + 1):
        model.train()
        for batch_x, batch_y in loader:
            optimizer.zero_grad(set_to_none=True)
            loss = loss_function(model(batch_x.to(device)), batch_y.to(device))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
        model.eval()
        with torch.no_grad():
            val_loss = float(
                loss_function(model(x_validation_tensor), y_validation_tensor).item()
            )
        if val_loss < best_loss:
            best_loss = val_loss
            best_epoch = epoch
            best_state = copy.deepcopy(model.state_dict())
            bad_epochs = 0
        else:
            bad_epochs += 1
            if bad_epochs >= int(model_config["patience"]):
                break
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    return model, best_epoch


def score_reliability(
    model: ReliabilityEstimator, windows: np.ndarray, device: str
) -> np.ndarray:
    if len(windows) == 0:
        return np.empty(0, dtype=np.float32)
    model.eval()
    with torch.no_grad():
        logits = model(torch.from_numpy(windows).float().to(device))
        return torch.sigmoid(logits).cpu().numpy()
