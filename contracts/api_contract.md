# API Contract

Base path: `/api/v1`.

All reading and prediction response timestamps are serialized in UTC with a `Z` suffix. Timestamp query parameters may use any timezone offset; filtering compares equivalent instants.

## Endpoints

### `GET /health`

Returns HTTP 200 with backend dependency status. Mock mode returns
`aws_connected: false` and `ml_inference_connected: false`. Cloud mode reports
AWS storage/artifact connectivity, but `ml_inference_connected` remains false
until an inference-worker health check is available; artifact presence alone
does not prove the SQS worker is running. `status` may be `ok` or `degraded`.

```json
{
  "status": "ok",
  "aws_connected": false,
  "ml_inference_connected": false,
  "synthetic_data_indicator": "SIMULATED_ESTIMATE"
}
```

Select the repository explicitly with `BACKEND_REPOSITORY=mock` (default) or
`BACKEND_REPOSITORY=cloud`. Cloud mode requires `S3_BUCKET_NAME`, uses
`DYNAMODB_TABLE_NAME` (default `GlucoseOperational`) and `MODEL_VERSION`
(default `v0.1.0`), and never falls back to mock data if AWS is unavailable.
Cloud dependency failures use the standard `error.code`,
`error.message`, and `error.request_id` envelope with HTTP 503.

### `GET /readings/latest`

Returns the latest simulated sensor reading and any associated prediction. The outer `reading_id`, `device_id`, and `timestamp` fields match the nested reading. `prediction` is `null` when no prediction is associated with the latest reading.

```json
{
  "device_id": "SIM-DEVICE-001",
  "reading_id": "READING-SIM-DEVICE-001-20261218T103000Z-000001",
  "timestamp": "2026-12-18T10:30:00Z",
  "reading": {},
  "prediction": {},
  "synthetic_data_indicator": "SIMULATED_ESTIMATE"
}
```

### `GET /readings/history?device_id=SIM-DEVICE-001&start=...&end=...&limit=100`

Returns paginated historical readings. `limit` must be between 1 and 1000.

### `GET /predictions/latest?device_id=SIM-DEVICE-001`

Returns the latest object matching `contracts/ml_output.schema.json`.
When `prediction_status` is `error`, `estimated_glucose_mg_dl` is `null`;
failed inference must not be represented with a fabricated numeric estimate.

### `GET /predictions/history?device_id=SIM-DEVICE-001&start=...&end=...&limit=100`

Returns paginated synthetic glucose predictions.

### `GET /evaluation`

Returns model metrics, model version, split details, and a synthetic-data disclaimer. The response follows `contracts/evaluation.schema.json`. It also preserves artifact-derived top-level metadata (such as training configuration, window configuration, architectures, and dataset metadata); additional top-level properties are allowed.

## Error format

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Human-readable explanation",
    "request_id": "uuid"
  }
}
```

## Dashboard requirements

The dashboard must distinguish:

- raw simulated sensor readings;
- synthetic reference labels;
- synthetic/estimated glucose predictions;
- model evaluation metrics.

Prediction and sensor values must not be mislabeled as clinical measurements.

