import math

import numpy as np
import pytest
import torch

from ml.metrics import clamp_predictions, grouped_metrics, regression_metrics
from ml.models import (
    CNNRegressor,
    HybridAttentionRegressor,
    TemporalAttention,
    build_random_forest,
    random_forest_parameters,
)
from ml.train import TrainingConfig, predict_torch_model, train_torch_model


def test_cnn_forward_shape_and_architecture():
    torch.manual_seed(0)
    model = CNNRegressor()
    inputs = torch.randn(4, 9, 60)
    output = model(inputs)
    assert output.shape == (4, 1)
    architecture = model.architecture()
    assert architecture["input_channels"] == 9
    assert architecture["conv_channels"] == [64, 128]


def test_attention_weights_sum_to_one_and_context_shape():
    torch.manual_seed(0)
    attention = TemporalAttention(feature_dim=128, hidden_dim=64)
    features = torch.randn(5, 128, 60)
    context, weights = attention(features)
    assert context.shape == (5, 128)
    assert weights.shape == (5, 60)
    assert torch.all(weights >= 0)
    assert torch.allclose(weights.sum(dim=1), torch.ones(5), atol=1e-6)


def test_hybrid_encoder_outputs_128_attention_features():
    torch.manual_seed(0)
    model = HybridAttentionRegressor()
    inputs = torch.randn(3, 9, 60)
    prediction, weights = model(inputs, return_weights=True)
    assert prediction.shape == (3, 1)
    assert weights.shape == (3, 60)
    assert torch.allclose(weights.sum(dim=1), torch.ones(3), atol=1e-6)
    context, _ = model.encode(inputs)
    assert context.shape == (3, 128)
    architecture = model.architecture()
    assert architecture["attention_output_dim"] == 128
    assert architecture["attention_hidden_dim"] == 64


def test_random_forest_baseline_fits_and_predicts():
    rng = np.random.default_rng(0)
    features = rng.normal(size=(20, 72)).astype(np.float32)
    targets = np.linspace(80, 160, 20)
    forest = build_random_forest(seed=7)
    forest.fit(features, targets)
    predictions = forest.predict(features[:3])
    assert predictions.shape == (3,)
    params = random_forest_parameters(seed=7)
    assert params["random_state"] == 7
    assert params["n_estimators"] == 300
    assert params["min_samples_leaf"] == 2


def test_training_loop_smoke_on_tiny_synthetic_data():
    torch.manual_seed(0)
    rng = np.random.default_rng(2)
    train_x = rng.normal(size=(12, 9, 60)).astype(np.float32)
    train_y = rng.normal(size=(12,)).astype(np.float32)
    val_x = rng.normal(size=(4, 9, 60)).astype(np.float32)
    val_y = rng.normal(size=(4,)).astype(np.float32)
    model = CNNRegressor()
    config = TrainingConfig(epochs=2, batch_size=4, patience=2, device="cpu", seed=1)
    trained, info = train_torch_model(model, train_x, train_y, val_x, val_y, config)
    assert info["epochs_run"] == 2
    assert 1 <= info["best_epoch"] <= 2
    predictions = predict_torch_model(trained, val_x, device=torch.device("cpu"))
    assert predictions.shape == (4,)
    assert np.all(np.isfinite(predictions))


def test_regression_metrics_known_values():
    metrics = regression_metrics(np.array([100.0, 200.0]), np.array([110.0, 190.0]))
    assert metrics["mae"] == pytest.approx(10.0)
    assert metrics["rmse"] == pytest.approx(10.0)
    assert metrics["mape"] == pytest.approx(7.5)
    assert metrics["r2"] == pytest.approx(0.96)
    assert metrics["sample_count"] == 2


def test_metrics_clamp_predictions_to_contract_range():
    assert clamp_predictions(np.array([10.0, 500.0]))[0] == 40.0
    assert clamp_predictions(np.array([10.0, 500.0]))[1] == 400.0
    metrics = regression_metrics(np.array([40.0, 400.0]), np.array([10.0, 500.0]))
    assert metrics["mae"] == pytest.approx(0.0)
    assert metrics["rmse"] == pytest.approx(0.0)


def test_grouped_metrics_by_scenario_and_session():
    y_true = np.array([100.0, 110.0, 200.0, 220.0])
    y_pred = np.array([102.0, 108.0, 190.0, 230.0])
    groups = ["normal", "normal", "high", "high"]
    result = grouped_metrics(y_true, y_pred, groups)
    assert set(result) == {"normal", "high"}
    assert result["normal"]["sample_count"] == 2
    assert result["high"]["sample_count"] == 2
    assert all(not math.isnan(item["rmse"]) for item in result.values())
