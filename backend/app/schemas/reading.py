from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class Reading(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reading_id: str = Field(min_length=1, max_length=128, pattern=r"^READING-[A-Z0-9-]+$")
    device_id: str = Field(min_length=1, max_length=64, pattern=r"^SIM-[A-Z0-9-]+$")
    timestamp: str
    nir_intensity: float = Field(ge=0, le=1)
    ppg_red: float = Field(ge=0, le=1)
    ppg_ir: float = Field(ge=0, le=1)
    temperature_c: float = Field(ge=20, le=45)
    motion_x: float = Field(ge=-16, le=16)
    motion_y: float = Field(ge=-16, le=16)
    motion_z: float = Field(ge=-16, le=16)
    contact_pressure: float = Field(ge=0, le=1)
    signal_quality: int = Field(ge=0, le=100)


class LatestReading(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str
    reading_id: str
    timestamp: str
    reading: Reading
    prediction: Optional[dict] = None
    synthetic_data_indicator: str = "SIMULATED_ESTIMATE"
