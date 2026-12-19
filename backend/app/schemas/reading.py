from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import JsonInteger, JsonNumber, Timestamp
from .prediction import Prediction


class Reading(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    reading_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^READING-[A-Z0-9-]+$",
    )
    device_id: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^SIM-[A-Z0-9-]+$",
    )
    timestamp: Timestamp
    nir_intensity: JsonNumber = Field(ge=0, le=1)
    ppg_red: JsonNumber = Field(ge=0, le=1)
    ppg_ir: JsonNumber = Field(ge=0, le=1)
    temperature_c: JsonNumber = Field(ge=20, le=45)
    motion_x: JsonNumber = Field(ge=-16, le=16)
    motion_y: JsonNumber = Field(ge=-16, le=16)
    motion_z: JsonNumber = Field(ge=-16, le=16)
    contact_pressure: JsonNumber = Field(ge=0, le=1)
    signal_quality: JsonInteger = Field(ge=0, le=100)


class LatestReading(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    device_id: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^SIM-[A-Z0-9-]+$",
    )
    reading_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^READING-[A-Z0-9-]+$",
    )
    timestamp: Timestamp
    reading: Reading
    prediction: Prediction | None = None
    synthetic_data_indicator: Literal["SIMULATED_ESTIMATE"]
