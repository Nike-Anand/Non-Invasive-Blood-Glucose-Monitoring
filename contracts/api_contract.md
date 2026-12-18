# API Contract

Base path: `/api/v1`.

## Endpoints

### `GET /readings/latest`

Returns the latest simulated sensor reading and any associated prediction.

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

Returns model metrics, model version, split details, and a synthetic-data disclaimer.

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

