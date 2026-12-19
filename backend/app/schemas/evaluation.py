from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="allow")

    model_version: str = Field(pattern=r"^v[0-9]+\.[0-9]+\.[0-9]+$")
    preprocessing_version: str
    held_out_test_session_ids: list[str]
    validation_session_ids: list[str]
    train_session_ids: list[str]
    synthetic_data_disclaimer: str
    synthetic_data_indicator: str = "SIMULATED_ESTIMATE"
    models: dict[str, dict[str, Any]]
