# Integration and Testing

## Integration order

1. Validate all JSON examples against schemas.
2. Replay a local sensor payload through Member 1.
3. Validate Member 1 CSV/JSON in Member 2.
4. Feed mock prediction JSON through Member 3's API/dashboard.
5. Integrate IoT Core, Rule, and Lambda.
6. Integrate S3/DynamoDB.
7. Integrate model inference.
8. Run end-to-end simulator-to-dashboard tests.

## Independent tests

### Member 1

- generator range and scenario tests;
- JSON schema validation;
- CSV consistency;
- MQTT publish/reconnect/retry tests.
- reading ID uniqueness and duplicate replay tests.
- no reference glucose field in MQTT payload tests.

### Member 2

- preprocessing and window tests;
- feature contract tests;
- target leakage tests;
- baseline and hybrid training tests;
- prediction schema and metric tests.
- join sensor JSON/CSV to reference JSON/CSV by exact reading_id and reject unmatched/duplicate IDs.
- target-leakage tests that fail if `reference_glucose_mg_dl`, `glucose_source`, or `simulation_scenario` enters features.
- verify the fixed input shape `[batch, 9, 60]`.

### Member 3

- Lambda unit/integration tests;
- S3/DynamoDB tests;
- API valid/invalid request tests;
- React component/API/chart tests;
- loading/error/empty states.
- reading/prediction DynamoDB key-prefix and overwrite tests.

## End-to-end cases

- normal reading;
- missing optional/required field;
- delayed reading;
- invalid range;
- poor contact;
- motion artifact;
- signal-quality drop;
- duplicate `reading_id`;
- MQTT reconnect;
- AWS unavailable.

Use lightweight pytest and React test tooling. Avoid unnecessary infrastructure or expensive test services.

## Dataset splitting and leakage prevention

Split by complete simulation session or generated sequence, never by random individual neighboring rows.

- Hold out an independent test session/sequence before any preprocessing fitting.
- Divide remaining sessions into training and validation groups.
- Generate windows only inside one session or sequence.
- Prevent overlapping windows across train, validation, and test datasets.
- Record session and window boundaries in test metadata.
- Fit missing-value handling, scaling, normalization, and feature encoders using training data only.
- Apply fitted preprocessing unchanged to validation and test windows.
- Join sensor readings to reference labels offline with exact `reading_id`.
- Add the label only after the sensor feature window is complete.
- Never place `reference_glucose_mg_dl`, `glucose_source`, or `simulation_scenario` in predictor features.

Add tests that compare predictor column names and tensor channels against an explicit allowlist; assert that no label or session identifier is present. Any accidental leakage test failure blocks merge.

## Hybrid model tests

Member 2 should run three comparable experiments:

1. CNN regression.
2. Random Forest baseline.
3. CNN + Attention + Random Forest hybrid.

Required evidence for every experiment:

- MAE
- RMSE
- MAPE
- R²
- held-out test-set session IDs
- model and preprocessing versions
- clear synthetic-data disclaimer

No performance claim may imply clinical accuracy.

## Time-series inference tests

- 59 readings: no inference.
- 60 contiguous readings at 5-second intervals: valid inference window.
- 60 readings with a gap or out-of-order timestamps: reject or explicitly reassemble before inference.
- duplicate `reading_id`: no duplicate storage or double inference.
- conflicting payload for an existing `reading_id`: reject and log.
- out-of-order arrival: sort only for window construction and retain ingestion/audit timestamp evidence.
- repeated complete windows: prediction is triggered according to the documented cadence.
- model unavailable or invalid input: safe API error and `prediction_status: "error"`.

## DynamoDB overwrite tests

- Store a reading and prediction with the same device and timestamp.
- Assert separate sort keys and successful reads for both.
- Query latest reading and latest prediction separately.
- Verify TTL fields are not used as primary history storage.

