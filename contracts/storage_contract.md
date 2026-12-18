# Storage Contract

## Amazon S3

S3 is the historical store and source for training exports.

- Sensor history: `sensor-history/year=YYYY/month=MM/day=DD/device=<device_id>/<timestamp>/<reading_id>.json`
- Training datasets: `datasets/<dataset-version>/train.parquet` and `test.parquet`
- Model artifacts: `models/<model-version>/`
- Evaluation reports: `evaluation/<model-version>/metrics.json`
- Prefer partitioned Parquet for large datasets; use JSON for readable mock payloads and individual message replay.

Never duplicate the complete historical dataset in DynamoDB.

## Amazon DynamoDB

Use one DynamoDB table, `GlucoseOperational`, with entity-type sort keys so readings and predictions cannot overwrite each other.

- Partition key: `PK = DEVICE#<device_id>`
- Sort key: `SK = READING#<timestamp>#<reading_id>` or `SK = PREDICTION#<timestamp>#<prediction_id>`
- Reading fields: `reading_id`, sensor payload, ingestion status, and quality score.
- Prediction fields: `prediction_id`, `window_id`, `reading_ids`, estimate, model version, status, and synthetic indicator.
- `timestamp` is also stored as an ISO-8601 UTC attribute for filtering and replay.
- TTL: 30 days for operational rows unless longer retention is justified.

Access patterns:

1. Query `PK` with `SK begins_with("READING#")`, reverse sort order, for latest/historical readings.
2. Query `PK` with `SK begins_with("PREDICTION#")`, reverse sort order, for latest/historical predictions.
3. Query `PK` plus exact `SK` for a specific reading or prediction.
4. Use S3 for complete historical export and large date-range queries.

## DynamoDB-to-S3 workflow

The ingestion Lambda validates and writes:

1. S3 append/audit record;
2. DynamoDB latest reading;
3. asynchronous/route-connected prediction state.

S3 remains authoritative for historical replay and ML dataset construction.

