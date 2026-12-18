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

## Safety and credentials

- Never commit certificates, AWS keys, MQTT credentials, or `.env` files.
- Copy `.env.example` to `.env` for local values.
- Use AWS IoT certificates and IAM roles/least-privilege policies.
- Remove AWS resources after project demonstrations.

