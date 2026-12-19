from pydantic import BaseModel, ConfigDict, Field


class Prediction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prediction_id: str = Field(min_length=1)
    timestamp: str
    window_id: str = Field(min_length=1)
    reading_ids: list[str] = Field(min_length=60, max_length=60)
    estimated_glucose_mg_dl: float = Field(ge=40, le=400)
    model_version: str = Field(pattern=r"^v[0-9]+\.[0-9]+\.[0-9]+$")
    input_quality: int = Field(ge=0, le=100)
    prediction_status: str
    synthetic_data_indicator: str = "SIMULATED_ESTIMATE"
