# System Architecture

## Logical flow

```text
Member 1: simulator
  -> separate sensor and synthetic reference records keyed by reading_id
  -> Paho MQTT sensor-only payload
  -> AWS IoT Core
  -> IoT Rule
  -> Lambda validation/ingestion
       -> S3 historical sensor data
       -> DynamoDB READING entities
       -> ordered per-device time-series buffer
       -> 60-reading ML window

Member 2: ML service
  -> preprocessing and normalization fitted on training data only
  -> CNN feature extraction
  -> Attention pooling
  -> feature representation
  -> Random Forest Regression
  -> synthetic glucose estimate

Member 3: backend/API
  -> DynamoDB PREDICTION entity
  -> latest/history/evaluation API
  -> React/Recharts dashboard
```

## AWS choices

- AWS IoT Core: MQTT ingestion entry point.
- IoT Rules: route validated topics to Lambda and storage.
- Lambda: lightweight validation and ingestion; suitable for the student prototype.
- S3: raw/historical JSON, partitioned training datasets, and model artifacts.
- DynamoDB: latest readings/predictions rather than complete history.
- SageMaker: optional batch training/inference; do not provision an always-on endpoint unless cost and performance justify it.
- API Gateway: public HTTP access.
- CloudWatch: logs, metrics, alarms, and cost monitoring.
- Amplify: static React hosting.

No microservice, cache, or extra database is needed by default.

## DynamoDB design

Use one `GlucoseOperational` table with:

- `PK = DEVICE#<device_id>`
- `SK = READING#<timestamp>#<reading_id>` for sensor readings
- `SK = PREDICTION#<timestamp>#<prediction_id>` for predictions

Latest-reading queries use `PK` plus `SK begins_with("READING#")` with reverse sort order. Latest-prediction queries use `PK` plus `SK begins_with("PREDICTION#")` with reverse sort order. Complete history and training exports remain in S3. A 30-day TTL applies to operational rows unless a longer prototype period is explicitly justified.

## Proposed hybrid ML architecture

The Stage 1 model contract is fixed as follows:

```text
60 ordered sensor readings
  -> [batch, 9, 60] floating-point tensor
  -> Conv1d CNN
  -> [batch, 128, 60] CNN feature map
  -> temporal Attention
  -> [batch, 128] attended feature representation
  -> Random Forest Regression
  -> [batch, 1] estimated glucose in mg/dL
```

- Nine channels are `nir_intensity`, `ppg_red`, `ppg_ir`, `temperature_c`, `motion_x`, `motion_y`, `motion_z`, `contact_pressure`, and `signal_quality`.
- Batch dimension is omitted from descriptions below.
- CNN input: `[9, 60]`, in channel-first PyTorch format.
- CNN output: `[128, 60]` temporal feature sequence before attention.
- Attention input: `[128, 60]`, which may be represented internally as `[60, 128]`.
- Attention output: `[128]` context vector; time-step attention weights sum to 1.0.
- Features passed to Random Forest: the 128 floating-point attended features plus a defined, documented set of window-derived summary features only if Member 2 approves and the ML input contract is updated. The initial proposed representation is the 128 attention features alone.
- Final estimate: `estimated_glucose_mg_dl`, constrained by validation to 40-400 mg/dL.
- Reference glucose is the training/evaluation target only and must not appear in any tensor, feature column, or ML input object.

Member 2 owns the exact Conv1d filter sizes and non-linearities, but the input/output dimensions above are architectural Stage 1 targets. Member 2 must compare:

1. CNN-based regression model.
2. Random Forest baseline on flattened or engineered window features.
3. CNN + Attention + Random Forest hybrid.

No scientifically validated performance is claimed. Training and test reports must include MAE, RMSE, MAPE and R² for all compared approaches, with synthetic-data limitations clearly stated.

## Time-series inference

The default window is 60 readings at a 5-second sampling interval, giving a 295-second span from the first to last reading. Configuration may change these values later only through an approved contract change.

```text
MQTT sensor reading
  -> AWS IoT Core
  -> Lambda validation
  -> S3 historical storage
  -> DynamoDB READING entity
  -> ordered per-device accumulation
  -> complete 60-reading window
  -> ML inference interface
  -> synthetic glucose prediction
  -> DynamoDB PREDICTION entity
  -> backend API
  -> React dashboard
```

- Each reading is deduplicated by `reading_id`. The same reading/payload is replay-safe; conflicting payloads for the same ID are rejected.
- Out-of-order readings are ordered using UTC timestamp after duplicate removal.
- Incomplete windows are withheld; they are not padded or passed as complete inference input.
- Inference begins when the first complete window is assembled, and then for each configured forward window step. The exact trigger cadence is an implementation/configuration choice.
- Member 2 owns the model invocation interface and artifact format. The interface accepts `ml_input.schema.json` and returns `ml_output.schema.json`, including `window_id`, ordered `reading_ids`, `model_version`, and `synthetic_data_indicator`.

## Inference deployment options

- **Local/backend inference:** recommended for the student project. It is low-cost and simplest for a small PyTorch/Scikit-learn package, but it requires careful artifact packaging and resource sizing.
- **AWS Lambda inference:** practical for small model artifacts and low request volume, subject to package size, memory, cold starts, and PyTorch dependency limits.
- **SageMaker inference:** suitable for managed scaling or large artifacts, but unnecessary by default because it adds deployment, IAM, and likely endpoint cost.

Start with local/backend inference. Consider Lambda if deployment remains simple and dependency limits are met. Do not provision SageMaker unless a later review shows local or Lambda inference is insufficient.

## Model versioning

Model artifacts use semantic versions matching `vMAJOR.MINOR.PATCH`. Examples are not evidence of trained model quality. A versioned artifact manifest must identify preprocessing configuration, training session split, CNN/Attention dimensions, Random Forest parameters, and evaluation metrics.

