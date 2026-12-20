# Storage Contract

## Amazon S3

S3 is the historical store and source for training exports.

- Sensor history: `sensor-history/year=YYYY/month=MM/day=DD/device=<device_id>/<timestamp>/<reading_id>.json`
- Training datasets: `datasets/<dataset-version>/train.parquet` and `test.parquet`
- Model artifacts: `models/<model-version>/`
- Evaluation reports: `evaluation/<model-version>/metrics.json`
- Prefer partitioned Parquet for large datasets; use JSON for readable mock payloads and individual message replay.
- The timestamp in the S3 object key and stored sensor payload uses the canonical UTC representation `YYYY-MM-DDTHH:MM:SS.ffffffZ`. Accepted zero-offset timestamps are normalized to this form after validation. Fractional digits beyond the sixth may be discarded only when they are all zero; nonzero precision beyond microseconds is rejected.
- `reading_id` is globally unique across devices and timestamps. Before writing history, ingestion conditionally claims `reading-id-registry/<reading_id>.json` with `If-None-Match: *`; the object contains the canonical sensor payload. An identical existing claim is a replay, while different content is a conflict. Registry objects must be retained for at least as long as any associated historical records and must not be expired independently.
- IAM access for the ingestion role is limited to the `sensor-history/` and `reading-id-registry/` object prefixes. The identity registry is an S3 object convention, not a new DynamoDB table or index.

Never duplicate the complete historical dataset in DynamoDB.

## Amazon DynamoDB

Use one DynamoDB table, `GlucoseOperational`, with entity-type sort keys so readings and predictions cannot overwrite each other.

- Partition key: `PK = DEVICE#<device_id>`
- Sort key: `SK = READING#<timestamp>#<reading_id>` or `SK = PREDICTION#<timestamp>#<prediction_id>`
- Reading fields: `reading_id`, sensor payload, ingestion status, and quality score.
- Prediction fields: `prediction_id`, `window_id`, `reading_ids`, estimate, model version, status, synthetic indicator, `device_id`, `window_start`, and `window_end`. Error-status predictions have a null estimate; successful statuses require a numeric estimate.
- `timestamp` is also stored as the canonical ISO-8601 UTC attribute `YYYY-MM-DDTHH:MM:SS.ffffffZ` for filtering and replay, and the same canonical value is used in the reading sort key.
- TTL: 30 days for operational rows unless longer retention is justified.
- Prediction key: `SK = PREDICTION#<window_end>#<prediction_id>`. The prediction ID is deterministic for the model version and `window_id`, so duplicate SQS deliveries target the same record.

Access patterns:

1. Query `PK` with `SK begins_with("READING#")`, reverse sort order, for latest/historical readings.
2. Query `PK` with `SK begins_with("PREDICTION#")`, reverse sort order, for latest/historical predictions.
3. Query `PK` plus exact `SK` for a specific reading or prediction.
4. Use S3 for complete historical export and large date-range queries.

The inference worker revalidates each SQS window against the 60 stored
readings, performs a conditional prediction write, and deletes the SQS message
only after storage succeeds or an identical prediction is verified. Delivery
is at least once. Consumers and operators must treat `window_id` as the
logical idempotency key; no exactly-once guarantee is provided.

The cloud-backed API reads readings and predictions from DynamoDB and loads
`evaluation/<model-version>/metrics.json` plus
`models/<model-version>/manifest.json` from S3. It does not fall back to local
mock data when those dependencies fail.

## DynamoDB-to-S3 workflow

The ingestion Lambda validates and writes:

1. S3 append/audit record;
2. DynamoDB operational reading;
3. enqueue any completed ML-input window to the configured durable window queue.

S3 remains authoritative for historical replay and ML dataset construction.
The conditional reading-ID registry provides global identity ownership before
the historical object is written; a reserved ID remains retryable by the
identical payload after a partial failure.

