# PulseLab Monitoring Dashboard

Responsive React + TypeScript dashboard for the local non-invasive glucose monitoring prototype. It displays backend-provided synthetic sensor data, model estimates, and evaluation metrics; it does not measure blood glucose or provide medical guidance.

> **Synthetic data only — not a clinically validated glucose meter.**

## Requirements

- Node.js 20.19+ or 22.12+
- npm
- The project backend running locally for live API data

## Install and run

```powershell
cd frontend
npm ci
npm run dev
```

Vite serves the dashboard at `http://localhost:5173`.

## Configuration

The API base URL defaults to `http://127.0.0.1:8000/api/v1`. To use another backend, create a local `.env` file in this directory (do not commit secrets) and set:

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000/api/v1
```

The backend must allow the dashboard origin in its `FRONTEND_ORIGIN` setting (default `http://localhost:5173`). Restart the backend after changing that setting. The dashboard sends same-origin JSON `GET` requests and does not send credentials.

## Dashboard sections

- **Overview** — latest sensor input and model estimate, health state, and separate signal-quality and prediction trends.
- **Readings** — sensor history, device/time filters, limit (1–1000), and actual sensor fields.
- **Predictions** — latest estimate, prediction history and statuses, with estimates clearly labeled as synthetic model output.
- **Model evaluation** — artifact-derived regression metrics, scenario/session results, and available dataset split information. The API's current evaluation schema supplies MAE, RMSE, MAPE, R², and sample counts; classification metrics such as accuracy, precision, recall, F1-score, ROC-AUC, and PR-AUC are not present in the current response and are not fabricated.

All displayed reading and prediction timestamps are rendered in UTC. History date/time controls accept local browser time and convert it to ISO-8601 UTC before sending the request. The API client validates successful response shapes and surfaces the backend's structured error message and request ID.

## API endpoints

Base path: `/api/v1`

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Local service status |
| GET | `/readings/latest?device_id=...` | Latest sensor reading |
| GET | `/readings/history?device_id=...&start=...&end=...&limit=...` | Filtered reading history |
| GET | `/predictions/latest?device_id=...` | Latest model prediction |
| GET | `/predictions/history?device_id=...&start=...&end=...&limit=...` | Filtered prediction history |
| GET | `/evaluation` | Model evaluation artifact |

Unavailable latest/evaluation data is shown as unavailable when the API returns its documented 404. Network errors, other HTTP errors, and malformed successful responses are shown as errors rather than replaced with sample dashboard data.

## Scripts

```powershell
npm run dev       # start the Vite development server
npm run typecheck # TypeScript project checks
npm run lint      # Oxlint
npm test          # Vitest tests
npm run build     # TypeScript checks and production bundle
npm run preview   # serve the production bundle locally
```
