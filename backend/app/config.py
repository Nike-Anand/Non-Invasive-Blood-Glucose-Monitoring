import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DEVICE_ID = "SIM-DEVICE-001"
MODEL_VERSION = "v0.1.0"
ARTIFACTS_DIR = ROOT / "ml" / "artifacts" / MODEL_VERSION
SYNTHETIC_DATA_INDICATOR = "SIMULATED_ESTIMATE"
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").rstrip("/")

if not FRONTEND_ORIGIN or FRONTEND_ORIGIN == "*":
    raise ValueError("FRONTEND_ORIGIN must be a specific frontend origin, not a wildcard")
