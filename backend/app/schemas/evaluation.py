from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import JsonNumber


class RegressionMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    mae: JsonNumber
    rmse: JsonNumber
    mape: JsonNumber
    r2: JsonNumber
    sample_count: int = Field(strict=True, ge=1)


class ModelEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    validation: RegressionMetrics
    test: RegressionMetrics
    test_per_scenario: dict[str, RegressionMetrics]
    test_per_session: dict[str, RegressionMetrics]


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)

    model_version: str = Field(pattern=r"^v[0-9]+\.[0-9]+\.[0-9]+$")
    preprocessing_version: str
    held_out_test_session_ids: list[str]
    validation_session_ids: list[str]
    train_session_ids: list[str]
    synthetic_data_disclaimer: str
    synthetic_data_indicator: Literal["SIMULATED_ESTIMATE"]
    models: dict[str, ModelEvaluation]
