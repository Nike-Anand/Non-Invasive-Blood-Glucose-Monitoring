from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FEATURE_CHANNELS = (
    "nir_intensity",
    "ppg_red",
    "ppg_ir",
    "temperature_c",
    "motion_x",
    "motion_y",
    "motion_z",
    "contact_pressure",
    "signal_quality",
)

LABEL_COLUMN = "reference_glucose_mg_dl"

FORBIDDEN_FEATURE_FIELDS = frozenset(
    {
        "reference_glucose_mg_dl",
        "glucose_source",
        "simulation_scenario",
        "session_id",
        "scenario",
        "reading_id",
        "device_id",
        "timestamp",
    }
)

WINDOW_SIZE = 60
SAMPLING_INTERVAL_SECONDS = 5
WINDOW_STRIDE_TRAIN = 1
WINDOW_STRIDE_EVAL = 5

GLUCOSE_MIN = 40.0
GLUCOSE_MAX = 400.0
LOW_QUALITY_THRESHOLD = 50
CONV_CHANNELS_1 = 64
CONV_CHANNELS_2 = 128
ATTENTION_HIDDEN_DIM = 64
KERNEL_SIZE = 5
DROPOUT = 0.15

DEFAULT_DATASET_DIR = ROOT / "data" / "multi_session_full"
DEFAULT_ARTIFACTS_DIR = ROOT / "ml" / "artifacts"
DEFAULT_MODEL_VERSION = "v0.1.0"
PREPROCESSING_VERSION = "preprocessing-v1"

SENSOR_SCHEMA_PATH = ROOT / "contracts" / "sensor_data.schema.json"
REFERENCE_SCHEMA_PATH = ROOT / "contracts" / "glucose_reference.schema.json"
ML_INPUT_SCHEMA_PATH = ROOT / "contracts" / "ml_input.schema.json"
ML_OUTPUT_SCHEMA_PATH = ROOT / "contracts" / "ml_output.schema.json"

SYNTHETIC_DATA_DISCLAIMER = (
    "This model is trained on synthetic simulator data. Predictions are estimated "
    "values for a software prototype only and are not clinical measurements or "
    "real-world glucose estimates."
)
