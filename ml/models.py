from typing import Any

import torch
import torch.nn as nn
from sklearn.ensemble import RandomForestRegressor

from ml.config import (
    ATTENTION_HIDDEN_DIM,
    CONV_CHANNELS_1,
    CONV_CHANNELS_2,
    DROPOUT,
    FEATURE_CHANNELS,
    KERNEL_SIZE,
)


class ConvFeatureExtractor(nn.Module):
    def __init__(
        self,
        input_channels: int = len(FEATURE_CHANNELS),
        channels_1: int = CONV_CHANNELS_1,
        channels_2: int = CONV_CHANNELS_2,
        kernel_size: int = KERNEL_SIZE,
    ) -> None:
        super().__init__()
        padding = kernel_size // 2
        self.network = nn.Sequential(
            nn.Conv1d(input_channels, channels_1, kernel_size=kernel_size, padding=padding),
            nn.BatchNorm1d(channels_1),
            nn.ReLU(),
            nn.Conv1d(channels_1, channels_2, kernel_size=kernel_size, padding=padding),
            nn.BatchNorm1d(channels_2),
            nn.ReLU(),
        )
        self.output_dim = channels_2

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.network(inputs)


class CNNRegressor(nn.Module):
    def __init__(
        self,
        input_channels: int = len(FEATURE_CHANNELS),
        channels_1: int = CONV_CHANNELS_1,
        channels_2: int = CONV_CHANNELS_2,
        kernel_size: int = KERNEL_SIZE,
        dropout: float = DROPOUT,
    ) -> None:
        super().__init__()
        self.backbone = ConvFeatureExtractor(
            input_channels=input_channels,
            channels_1=channels_1,
            channels_2=channels_2,
            kernel_size=kernel_size,
        )
        self.dropout = nn.Dropout(dropout)
        self.head = nn.Linear(channels_2, 1)

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        features = self.backbone(inputs)
        pooled = features.mean(dim=-1)
        return self.head(self.dropout(pooled))

    def architecture(self) -> dict[str, Any]:
        return {
            "type": "cnn_regression",
            "input_channels": len(FEATURE_CHANNELS),
            "input_window": 60,
            "conv_channels": [CONV_CHANNELS_1, CONV_CHANNELS_2],
            "kernel_size": KERNEL_SIZE,
            "pooling": "global_average",
            "dropout": DROPOUT,
        }


class TemporalAttention(nn.Module):
    def __init__(self, feature_dim: int = CONV_CHANNELS_2, hidden_dim: int = ATTENTION_HIDDEN_DIM) -> None:
        super().__init__()
        self.feature_dim = feature_dim
        self.hidden_dim = hidden_dim
        self.scorer = nn.Sequential(
            nn.Linear(feature_dim, hidden_dim),
            nn.Tanh(),
            nn.Linear(hidden_dim, 1),
        )

    def forward(self, features: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        if features.ndim != 3:
            raise ValueError("attention input must have shape [batch, features, time]")
        sequence = features.transpose(1, 2)
        scores = self.scorer(sequence).squeeze(-1)
        weights = torch.softmax(scores, dim=1)
        context = torch.bmm(weights.unsqueeze(1), sequence).squeeze(1)
        return context, weights


class HybridAttentionRegressor(nn.Module):
    def __init__(
        self,
        input_channels: int = len(FEATURE_CHANNELS),
        channels_1: int = CONV_CHANNELS_1,
        channels_2: int = CONV_CHANNELS_2,
        attention_hidden_dim: int = ATTENTION_HIDDEN_DIM,
        kernel_size: int = KERNEL_SIZE,
        dropout: float = DROPOUT,
    ) -> None:
        super().__init__()
        self.backbone = ConvFeatureExtractor(
            input_channels=input_channels,
            channels_1=channels_1,
            channels_2=channels_2,
            kernel_size=kernel_size,
        )
        self.attention = TemporalAttention(feature_dim=channels_2, hidden_dim=attention_hidden_dim)
        self.dropout = nn.Dropout(dropout)
        self.head = nn.Linear(channels_2, 1)

    def encode(self, inputs: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        features = self.backbone(inputs)
        return self.attention(features)

    def forward(self, inputs: torch.Tensor, return_weights: bool = False):
        context, weights = self.encode(inputs)
        prediction = self.head(self.dropout(context))
        if return_weights:
            return prediction, weights
        return prediction

    def architecture(self) -> dict[str, Any]:
        return {
            "type": "cnn_attention_random_forest",
            "input_channels": len(FEATURE_CHANNELS),
            "input_window": 60,
            "conv_channels": [CONV_CHANNELS_1, CONV_CHANNELS_2],
            "kernel_size": KERNEL_SIZE,
            "attention_hidden_dim": ATTENTION_HIDDEN_DIM,
            "attention_output_dim": CONV_CHANNELS_2,
            "attention_pooling": "temporal_softmax_weighted_sum",
            "dropout": DROPOUT,
        }


def random_forest_parameters(seed: int = 42) -> dict[str, Any]:
    return {
        "n_estimators": 300,
        "criterion": "squared_error",
        "max_depth": None,
        "min_samples_split": 2,
        "min_samples_leaf": 2,
        "max_features": 1.0,
        "bootstrap": True,
        "random_state": seed,
        "n_jobs": -1,
    }


def build_random_forest(seed: int = 42) -> RandomForestRegressor:
    return RandomForestRegressor(**random_forest_parameters(seed))
