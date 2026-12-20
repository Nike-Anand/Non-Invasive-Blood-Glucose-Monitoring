from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import JsonInteger, JsonNumber, ReadingID, Timestamp


class Prediction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    prediction_id: str = Field(min_length=1)
    timestamp: Timestamp
    window_id: str = Field(min_length=1)
    reading_ids: list[ReadingID] = Field(min_length=60, max_length=60)
    estimated_glucose_mg_dl: JsonNumber | None = Field(ge=40, le=400)
    model_version: str = Field(pattern=r"^v[0-9]+\.[0-9]+\.[0-9]+$")
    input_quality: JsonInteger = Field(ge=0, le=100)
    prediction_status: Literal["ok", "low_quality", "error"]
    synthetic_data_indicator: Literal["SIMULATED_ESTIMATE"]

    @model_validator(mode="after")
    def validate_estimate_status(self):
        if self.prediction_status == "error" and self.estimated_glucose_mg_dl is not None:
            raise ValueError("error predictions must not include a glucose estimate")
        if self.prediction_status != "error" and self.estimated_glucose_mg_dl is None:
            raise ValueError("successful predictions must include a glucose estimate")
        return self
