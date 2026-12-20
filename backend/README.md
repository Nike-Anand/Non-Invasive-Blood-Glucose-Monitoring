# Member 3 Backend Mock API

The backend exposes the project API contract without AWS credentials or live model inference.

## Purpose

- Serve deterministic mock sensor readings.
- Serve synthetic mock predictions linked to reading IDs.
- Serve evaluation metrics from the existing `ml/artifacts/v0.1.0` artifacts.
- Provide structured validation and error responses.
- Prepare a repository/service boundary for future AWS integration.

This is a synthetic glucose-estimation prototype. It is not a clinically validated medical device.

## Architecture

```text
FastAPI route
  -> service
  -> repository interface
  -> mock repository
```

AWS repositories can replace `MockRepository` later without changing route contracts.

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

## Future AWS integration

Replace `MockRepository` with an AWS-backed repository implementing the same repository interface. Add DynamoDB/S3 ingestion and 60-reading window orchestration separately. Do not implement AWS credentials or resources in this mock phase.
