# Integration Contract

## Contract ownership

Member 1 owns the simulator and sensor/reference payload producers. Member 2 owns preprocessing and prediction payloads. Member 3 owns transport, storage, APIs, and dashboard consumption. One named contract coordinator, preferably Member 3, records shared contract decisions, but changes require all members' agreement.

## Data flow

```text
Member 1 simulator
  -> Sensor JSON per sensor_data.schema.json
  -> unique reading_id
  -> MQTT per mqtt_contract.md
  -> AWS IoT Core

Member 3 ingestion
  -> validated sensor record to S3
  -> operational reading to DynamoDB
  -> completed ML input window to durable SQS queue
  -> Member 3 inference worker revalidates the stored window

Member 2
  -> ML input window without reference_glucose_mg_dl
  -> 60-reading time-series window
  -> hybrid estimate per ml_output.schema.json
  -> prediction result conditionally persisted by Member 3

Member 3 backend/dashboard
  -> explicitly selected mock or cloud repository
  -> API payload per api_contract.md
  -> explicit synthetic data indicators
```

## Example sensor payload

```json
{
  "reading_id": "READING-SIM-DEVICE-001-20261218T103000Z-000001",
  "device_id": "SIM-DEVICE-001",
  "timestamp": "2026-12-18T10:30:00Z",
  "nir_intensity": 0.72,
  "ppg_red": 0.68,
  "ppg_ir": 0.74,
  "temperature_c": 33.2,
  "motion_x": 0.02,
  "motion_y": -0.01,
  "motion_z": 1.01,
  "contact_pressure": 0.83,
  "signal_quality": 92
}
```

## Example prediction payload

```json
{
  "prediction_id": "pred-v0.1.0-WINDOW-SIM-DEVICE-001-20261218T103000Z",
  "timestamp": "2026-12-18T10:34:55Z",
  "window_id": "WINDOW-SIM-DEVICE-001-20261218T103000Z",
  "reading_ids": [
    "READING-SIM-DEVICE-001-20261218T103000Z-000001",
    "READING-SIM-DEVICE-001-20261218T103005Z-000002",
    "READING-SIM-DEVICE-001-20261218T103010Z-000003",
    "READING-SIM-DEVICE-001-20261218T103015Z-000004",
    "READING-SIM-DEVICE-001-20261218T103020Z-000005",
    "READING-SIM-DEVICE-001-20261218T103025Z-000006",
    "READING-SIM-DEVICE-001-20261218T103030Z-000007",
    "READING-SIM-DEVICE-001-20261218T103035Z-000008",
    "READING-SIM-DEVICE-001-20261218T103040Z-000009",
    "READING-SIM-DEVICE-001-20261218T103045Z-000010",
    "READING-SIM-DEVICE-001-20261218T103050Z-000011",
    "READING-SIM-DEVICE-001-20261218T103055Z-000012",
    "READING-SIM-DEVICE-001-20261218T103100Z-000013",
    "READING-SIM-DEVICE-001-20261218T103105Z-000014",
    "READING-SIM-DEVICE-001-20261218T103110Z-000015",
    "READING-SIM-DEVICE-001-20261218T103115Z-000016",
    "READING-SIM-DEVICE-001-20261218T103120Z-000017",
    "READING-SIM-DEVICE-001-20261218T103125Z-000018",
    "READING-SIM-DEVICE-001-20261218T103130Z-000019",
    "READING-SIM-DEVICE-001-20261218T103135Z-000020",
    "READING-SIM-DEVICE-001-20261218T103140Z-000021",
    "READING-SIM-DEVICE-001-20261218T103145Z-000022",
    "READING-SIM-DEVICE-001-20261218T103150Z-000023",
    "READING-SIM-DEVICE-001-20261218T103155Z-000024",
    "READING-SIM-DEVICE-001-20261218T103200Z-000025",
    "READING-SIM-DEVICE-001-20261218T103205Z-000026",
    "READING-SIM-DEVICE-001-20261218T103210Z-000027",
    "READING-SIM-DEVICE-001-20261218T103215Z-000028",
    "READING-SIM-DEVICE-001-20261218T103220Z-000029",
    "READING-SIM-DEVICE-001-20261218T103225Z-000030",
    "READING-SIM-DEVICE-001-20261218T103230Z-000031",
    "READING-SIM-DEVICE-001-20261218T103235Z-000032",
    "READING-SIM-DEVICE-001-20261218T103240Z-000033",
    "READING-SIM-DEVICE-001-20261218T103245Z-000034",
    "READING-SIM-DEVICE-001-20261218T103250Z-000035",
    "READING-SIM-DEVICE-001-20261218T103255Z-000036",
    "READING-SIM-DEVICE-001-20261218T103300Z-000037",
    "READING-SIM-DEVICE-001-20261218T103305Z-000038",
    "READING-SIM-DEVICE-001-20261218T103310Z-000039",
    "READING-SIM-DEVICE-001-20261218T103315Z-000040",
    "READING-SIM-DEVICE-001-20261218T103320Z-000041",
    "READING-SIM-DEVICE-001-20261218T103325Z-000042",
    "READING-SIM-DEVICE-001-20261218T103330Z-000043",
    "READING-SIM-DEVICE-001-20261218T103335Z-000044",
    "READING-SIM-DEVICE-001-20261218T103340Z-000045",
    "READING-SIM-DEVICE-001-20261218T103345Z-000046",
    "READING-SIM-DEVICE-001-20261218T103350Z-000047",
    "READING-SIM-DEVICE-001-20261218T103355Z-000048",
    "READING-SIM-DEVICE-001-20261218T103400Z-000049",
    "READING-SIM-DEVICE-001-20261218T103405Z-000050",
    "READING-SIM-DEVICE-001-20261218T103410Z-000051",
    "READING-SIM-DEVICE-001-20261218T103415Z-000052",
    "READING-SIM-DEVICE-001-20261218T103420Z-000053",
    "READING-SIM-DEVICE-001-20261218T103425Z-000054",
    "READING-SIM-DEVICE-001-20261218T103430Z-000055",
    "READING-SIM-DEVICE-001-20261218T103435Z-000056",
    "READING-SIM-DEVICE-001-20261218T103440Z-000057",
    "READING-SIM-DEVICE-001-20261218T103445Z-000058",
    "READING-SIM-DEVICE-001-20261218T103450Z-000059",
    "READING-SIM-DEVICE-001-20261218T103455Z-000060"
  ],
  "estimated_glucose_mg_dl": 118.4,
  "model_version": "v0.1.0",
  "input_quality": 92,
  "prediction_status": "ok",
  "synthetic_data_indicator": "SIMULATED_ESTIMATE"
}
```


## Offline label mapping

Member 1 supplies separate sensor and reference-label files. Member 2 joins them by exact `reading_id`:

```text
sensor_readings.reading_id = glucose_reference.reading_id
```

The join must be one-to-one and unique. It must reject missing or duplicate IDs. `reference_glucose_mg_dl` is added only to the offline training row as the target; it is never placed in the sensor MQTT payload or any ML predictor feature vector. Offline windows are assembled only after the sensor/reference join, and evaluation targets are aligned to each window's labeled endpoint.

## Reading and inference workflow

```text
MQTT sensor reading
  -> AWS IoT Core
  -> Lambda schema and reading_id validation
  -> S3 historical sensor record
  -> DynamoDB READING entity
  -> bounded per-device DynamoDB query and 60-reading window validation
  -> durable SQS window delivery
  -> inference worker revalidates stored readings
  -> synthetic glucose prediction
  -> conditional DynamoDB PREDICTION entity write
  -> SQS acknowledgement after persistence
  -> backend/API
  -> React dashboard
```

- Member 3 accumulates readings in a DynamoDB/S3-backed or deliberately bounded in-memory buffer per `device_id`.
- The initial model contract uses 60 readings at a configured 5-second interval. The implementation may expose this as configuration, but 60 and 5 seconds are the Stage 1 defaults.
- A window is incomplete until all 60 ordered records exist. It is withheld until complete; a model must not infer from a padded, silently truncated window.
- Out-of-order readings are ordered by UTC `timestamp` after de-duplication. Duplicate `reading_id` values are replayed without a second write. Conflicting payloads for the same ID are logged and rejected.
- Inference is triggered when a complete window first becomes available and at each subsequent configured 5-second step. Initial implementation may predict on every complete 5-second step; later scheduling remains cost-driven.
- `ml.inference.GlucosePredictor` accepts the validated 60-reading input, loads a versioned local artifact set, and emits `ml_output.schema.json`. The separate `cloud.inference_worker` polls SQS, re-queries bounded DynamoDB history, and requires an exact match to the queued window before inference.
- The worker conditionally stores a deterministic prediction ID derived from model version and `window_id`. It deletes a queue message only after an identical/successful prediction is durable. Delivery remains at least once; consumers must deduplicate by `window_id`. An error prediction has a null estimate and remains retryable; a later successful retry may conditionally upgrade that record.
- The inference worker is a separately operated process, not a Lambda or ECS service provisioned by the SAM stack. Its runtime must include the selected ML artifacts and ML dependencies, and its execution role must use the stack's least-privilege inference-worker policy. Compute hosting, scaling, and worker health monitoring remain deployment decisions.
- Cloud API mode is selected explicitly. It reads operational rows from DynamoDB and evaluation metadata from S3; AWS failures are surfaced and never fall back to mock data. Mock mode remains the local default.

## Cloud window delivery boundary

The ingestion Lambda queries only the triggering device's existing
`DEVICE#<device_id>` partition and a sort-key range at most 295 seconds on each
side of the triggering timestamp. `WINDOW_MAX_RECORDS` bounds the fully
paginated query; the default is 119 records, matching that maximum span at the
contract's five-second cadence. Exceeding the configured limit fails closed;
the Lambda must not truncate the records and emit a potentially incomplete
window.

After both S3 and DynamoDB persistence and window validation succeed, each
complete window is sent to the encrypted standard `WindowQueue`. The queue is
the durable handoff; an asynchronous IoT Rule invocation does not deliver or
forward a Lambda return value. Delivery is at least once: a send that succeeds
at SQS but whose response is lost can be sent again when Lambda retries.
The standalone inference worker revalidates all 60 source readings, invokes
the selected model artifact, conditionally persists a prediction using a
deterministic ID, and acknowledges the message only after storage succeeds.
If the prediction write succeeds but its response is lost, a redelivery finds
and verifies the existing record before acknowledging. If the worker fails
after a prediction is stored but before SQS deletion, the same idempotent path
handles redelivery. A transient persisted error prediction can be
conditionally upgraded on a later successful inference. Exhausted messages
move to `WindowDeadLetterQueue`; this is at-least-once delivery, not exactly
once.

## Independence rules

- Member 1 supplies sample CSV/JSON and a mock MQTT publisher.
- Member 2 builds from sample files and never reads `reference_glucose_mg_dl` into features.
- Member 3 serves local mock APIs by default; cloud API access requires explicit repository selection and configured AWS permissions.
- Integration begins with contract validation, then payload replay, then worker/API service verification.

