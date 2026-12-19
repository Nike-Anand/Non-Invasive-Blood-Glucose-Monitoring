# Development Checklist

## Member 1 - Simulation and MQTT

- [x] Add `simulator/generators/`
- [x] Add NIR, PPG, temperature, motion, pressure, and quality generation
- [x] Add normal, low, high, motion, poor-contact, and drift scenarios
- [x] Separate synthetic reference labels from sensor features
- [x] Generate unique `reading_id` values for every reading
- [x] Deduplicate MQTT replay by `reading_id`
- [x] Export validated CSV and JSON samples
- [x] Implement Paho MQTT publishing and reconnect
- [x] Add range, schema, scenario, and MQTT tests

## Member 2 - ML

- [x] Load and validate sample CSV/JSON
- [x] Implement preprocessing and window preparation
- [x] Confirm reference glucose is label-only
- [x] Join sensor and reference records by exact `reading_id`
- [x] Reject missing or duplicate reading IDs
- [x] Add leakage tests for label/reference fields
- [x] Split by complete simulation session and avoid window overlap
- [x] Fit normalization/preprocessing on training data only
- [x] Keep a separate held-out test session
- [x] Compare CNN, Random Forest baseline, and CNN + Attention + Random Forest
- [x] Implement baseline model(s)
- [x] Implement CNN and Attention
- [x] Implement Random Forest and hybrid integration
- [x] Calculate MAE, RMSE, MAPE, and R²
- [x] Save versioned artifacts and prediction interface
- [x] Add leakage, training, metric, and prediction tests

## Member 3 - AWS, Backend, and Dashboard

- [ ] Document AWS resource diagram and least-privilege roles
- [ ] Implement IoT Rule and Lambda ingestion
- [ ] Configure S3 partitioning and DynamoDB latest state
- [ ] Implement separate DynamoDB READING and PREDICTION sort-key entities
- [ ] Verify reading/prediction storage cannot overwrite on equal timestamps
- [ ] Implement 60-reading, 5-second window accumulation and trigger logic
- [ ] Decide whether SageMaker is justified
- [ ] Implement API mock first
- [ ] Add API Gateway/backend routes
- [ ] Implement React dashboard with Recharts
- [ ] Add loading/error/empty states
- [ ] Add Lambda/API/component tests
- [ ] Configure CloudWatch and resource cleanup

## Shared

- [ ] Review and freeze Stage 0 contracts
- [ ] Assign contract change authors
- [ ] Protect `main` and `develop`
- [ ] Use feature branches and Conventional Commits
- [ ] Review cross-cutting pull requests
- [ ] Run independent and integration test suites
- [ ] Verify every dashboard label says synthetic/estimated

