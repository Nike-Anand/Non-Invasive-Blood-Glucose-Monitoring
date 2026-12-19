# Non-Invasive Glucose Monitoring Prototype

This repository plans and implements a software-only prototype that simulates optical and supporting sensor readings, publishes them over MQTT, processes them with AWS, predicts glucose estimates with a hybrid model, and presents results in a React dashboard.

> **Scientific limitation:** This project uses synthetic data and estimated predictions. It is not a clinically validated glucose meter. Synthetic reference glucose is a training label, never a model input, and must not be presented as real-world medical accuracy.

## Repository layout

- `simulator/`: synthetic optical/sensor data, scenarios, noise, MQTT publishing, and tests. Primary owner: Member 1.
- `ml/`: data validation, preprocessing, feature pipelines, hybrid CNN + Attention + Random Forest model, training, evaluation, inference, and tests. Primary owner: Member 2.
- `cloud/`: IoT rules, Lambda, S3, DynamoDB, optional SageMaker configuration, infrastructure, and monitoring. Primary owner: Member 3.
- `backend/`: API implementation and AWS-backed services. Primary owner: Member 3.
- `frontend/`: React dashboard. Primary owner: Member 3.
- `contracts/`: authoritative data, MQTT, API, storage, and integration contracts.
- `data/samples/`: small shared CSV/JSON examples for independent development.
- `docs/`: architecture, ownership, roadmap, testing, and status documents.
- `scripts/`: repeatable setup, validation, and integration helpers.
- `tests/`: cross-component integration tests.

## Stage 0 status

The repository is empty apart from Git metadata. This baseline establishes planning, contracts, ownership, sample payloads, and the collaboration workflow. Application implementation starts only after the Stage 0 contracts are accepted.

## Independent setup

Each member should use a separate virtual environment. Contract and sample data work can proceed immediately from this repository:

```powershell
cd Non-Invasive-Blood-Glucose-Monitoring
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
```

- Member 1: use `data/samples/sensor_readings.json` and `sensor_readings.csv`.
- Member 2: use the sample sensor JSON/CSV and `data/samples/ml_prediction.json`; do not use reference glucose as a predictor.
- Member 3: use `data/samples/mqtt_reading.json` and `data/samples/ml_prediction.json`; serve mock data until AWS and ML are connected.

See [docs/DEVELOPMENT_CHECKLIST.md](docs/DEVELOPMENT_CHECKLIST.md) for detailed member tasks.

## Architecture summary

```text
Python simulator -> MQTT -> AWS IoT Core -> IoT Rule -> Lambda
                                      -> S3 historical data
                                      -> DynamoDB latest reading
Lambda/Backend -> ML inference -> prediction storage -> API Gateway -> React dashboard
```

S3 is the historical dataset and artifact store. DynamoDB stores only recent readings and prediction state. SageMaker is optional and should be introduced only if serverless/local inference cannot meet the project budget or implementation needs.

## Local validation

No application dependencies are installed in the planning baseline. Once implementation starts, validation commands will be documented by each component. Contract-only validation can use a JSON Schema validator such as:

```powershell
python -m pip install jsonschema
python -c "import json,jsonschema; ... "
```

## Member 1 simulator

Generate 60 validated readings for the normal scenario:

```powershell
python -m simulator --count 60 --scenario normal --output-dir data/samples/generated
```

Supported scenarios are `normal`, `low`, `high`, `motion_artifact`, `poor_contact`, and `drift`. The CLI writes separate sensor and synthetic-reference JSON/CSV files. Sensor MQTT payloads contain no reference glucose labels.

Publish to a local or configured MQTT broker:

```powershell
python -m simulator --count 60 --scenario normal --mqtt --broker localhost --port 1883
```

### Synthetic glucose trajectory

Reference glucose is a separate synthetic label, not a clinical measurement and not an optical measurement. It follows a reproducible scenario-specific sine, random-walk, and gradual-trend trajectory with values bounded to the existing `40-400 mg/dL` reference schema.

For a synthetic relationship, glucose changes weakly influence NIR and PPG optical channels:

- NIR direct response: approximately `0.000180` normalized intensity per mg/dL from a `118 mg/dL` reference center.
- PPG red effective response: approximately `0.000308` normalized intensity per mg/dL, including `0.0001476` indirect through NIR plus `0.0001602` direct response.
- PPG infrared effective response: approximately `0.000362` normalized intensity per mg/dL, including `0.000162` indirect through NIR plus `0.0001998` direct response.

Independent optical noise, motion, contact pressure, and quality disturbances are also generated. Scenario names and fixed glucose categories are never included in sensor payloads or predictor features. Reference glucose is joined offline by `reading_id` only and must not enter the sensor/MQTT payload or ML feature vector.

### Scenario behavior

- `normal`: stable contact, low motion, and gradual synthetic glucose variation.
- `low`: lower glucose trajectory with smooth transitions and normal optical assumptions.
- `high`: higher glucose trajectory with gradual increases and decreases.
- `motion_artifact`: a temporary, ramped motion disturbance followed by recovery.
- `poor_contact`: intermittent contact loss with temporary low optical intensity and unstable contact, followed by recovery.
- `drift`: gradual sensor and temperature baseline drift separated from the stable synthetic glucose trajectory.

### Multi-session ML datasets

Generate the reproducible dev and full datasets:

```powershell
python scripts/generate_multisession_dataset.py
```

The dev set contains 6 sessions (1 per scenario) with 60 readings per session.
The full set contains 18 sessions (3 per scenario) with 300 readings per session.
Both use exact 5-second intervals and inject no timing gaps.

The exports are under `data/multi_session_dev/` and `data/multi_session_full/`.
Each directory contains combined sensor/reference CSV and JSON files plus:

- `dataset_metadata.json`: seed, generator version, interval, and synthetic-data disclaimer
- `session_manifest.json`: session IDs, scenario, seed, run ID, timestamps, and reading IDs
- `reading_session_manifest.json`: reading ID to session/scenario mapping

Sensor and reference files do not contain `session_id`; the session manifest is the
shared, external split key. Sensor/MQTT payloads and ML feature vectors never include
reference glucose or scenario fields.

## Safety and credentials

- Never commit certificates, AWS keys, MQTT credentials, or `.env` files.
- Copy `.env.example` to `.env` for local values.
- Use AWS IoT certificates and IAM roles/least-privilege policies.
- Remove AWS resources after project demonstrations.

