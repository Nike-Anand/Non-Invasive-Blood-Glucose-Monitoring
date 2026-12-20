# API Contract

Base path: `/api/v1`.

All reading and prediction response timestamps are serialized in UTC with a `Z` suffix. Timestamp query parameters may use any timezone offset; filtering compares equivalent instants.

## Endpoints

### `GET /health`

Returns HTTP 200 with the local mock service status:

```json
{
  "status": "ok",
  "aws_connected": false,
  "ml_inference_connected": false,
  "synthetic_data_indicator": "SIMULATED_ESTIMATE"
}
```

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

