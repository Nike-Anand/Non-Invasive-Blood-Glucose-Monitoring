# Member 3 Backend API

The backend exposes the project API contract through an explicitly selected
mock or cloud repository. Mock mode is the local default.

## Purpose

- Serve deterministic mock sensor readings.
- Serve synthetic mock predictions linked to reading IDs.
- Serve evaluation metrics from the existing `ml/artifacts/v0.1.0` artifacts.
- Provide structured validation and error responses.
- Read operational data from DynamoDB and evaluation metadata from S3 in cloud mode.

This is a synthetic glucose-estimation prototype. It is not a clinically validated medical device.

## Architecture

```text
FastAPI route
  -> service
  -> repository interface
  -> explicitly selected mock or cloud repository
```

Cloud mode never falls back to mock data when AWS services or required
artifacts are unavailable.

## Setup

From the repository root:

```powershell
python -m pip install -r backend/requirements.txt
```

## Run

```powershell
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Base URL: `http://127.0.0.1:8000/api/v1`

The local React origin defaults to `http://localhost:5173`. To use another
frontend origin, set `FRONTEND_ORIGIN` before starting the server:

```powershell
$env:FRONTEND_ORIGIN = "http://localhost:3000"
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

The backend permits GET requests and the `Authorization` and `Content-Type`
headers from that one configured origin. Credentialed cross-origin requests
are disabled.

## Repository selection

Mock mode is the default and requires no AWS configuration:

```powershell
$env:BACKEND_REPOSITORY = "mock"
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Select the cloud repository explicitly and provide the deployed S3 bucket,
operational table, and model version. The AWS SDK uses its standard credential
provider chain; do not put credentials in source files or command history:

```powershell
$env:BACKEND_REPOSITORY = "cloud"
$env:S3_BUCKET_NAME = "<HistoricalBucketName output>"
$env:DYNAMODB_TABLE_NAME = "<OperationalTableName output>"
$env:MODEL_VERSION = "v0.1.0"
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

The cloud repository strictly validates DynamoDB item keys, metadata, numeric
values, and API fields. It loads
`evaluation/<version>/metrics.json` and
`models/<version>/manifest.json` from S3. Attach the stack's
`BackendReadPolicyArn` to the API's execution role. AWS errors return a
structured HTTP 503; malformed persisted data returns a structured server
error. Neither condition switches the repository to mock mode.

## Endpoints

- `GET /health`
- `GET /readings/latest?device_id=SIM-DEVICE-001`
- `GET /readings/history?device_id=SIM-DEVICE-001&start=...&end=...&limit=100`
- `GET /predictions/latest?device_id=SIM-DEVICE-001`
- `GET /predictions/history?device_id=SIM-DEVICE-001&start=...&end=...&limit=100`
- `GET /evaluation`

History limit must be from 1 through 1000. Timestamp query values must be timezone-aware ISO-8601 strings.

## Mock data

The mock repository generates 71 deterministic sensor readings at five-second intervals and 12 deterministic synthetic predictions. Each prediction uses a rolling 60-reading window, advancing by one reading (five seconds) for each prediction. Evaluation metrics and split metadata are loaded from the existing v0.1.0 artifact files. No glucose reference label is used as a live reading or predictor.

## Testing

```powershell
python -m pytest backend/tests -q
```

The suite covers health, reading/prediction/evaluation routes, contract validation, structured errors, pagination, timestamps, missing resources, and internal failures.

## Inference worker

The SQS inference worker is a separate process, not hosted by this API. See
`cloud/README.md` for its runtime, model artifact, queue, and IAM setup.
The API health response reports AWS data/artifact connectivity, but does not
claim that the separately operated inference worker is connected.
