# Team Structure

## Member 1 - Sensor Simulation and MQTT

- Primary ownership: `simulator/`
- Responsibilities: synthetic optical and supporting sensors, reference glucose, scenarios, noise, CSV/JSON data, Paho MQTT, AWS IoT publishing.
- Interfaces: sensor schema, reference schema, MQTT contract, sample payloads.
- Owns reading ID generation and the one-to-one reference-label mapping key.

## Member 2 - Machine Learning and Prediction

- Primary ownership: `ml/`
- Responsibilities: validation, preprocessing, windows, CNN/Attention/Random Forest, hybrid integration, training, metrics, artifacts, inference.
- Interfaces: sensor and ML input schemas, reference label contract, ML output contract.
- Owns time-series window preparation and the ML inference interface.

## Member 3 - AWS, Backend, and Dashboard

- Primary ownership: `cloud/`, `backend/`, `frontend/`
- Responsibilities: IoT rules, Lambda, S3, DynamoDB, optional SageMaker, API Gateway, backend APIs, React/Recharts dashboard, monitoring.
- Interfaces: MQTT, storage, API, integration, and ML output contracts.
- Owns DynamoDB entity keys, prediction retrieval, and prediction API integration.

## Shared rules

- All members agree on shared contracts before dependent code merges.
- Member 3 acts as initial contract coordinator; every coordinated change has one named author.
- Cross-member interface changes require review from the members that consume or produce it.
- No member changes a shared schema or API independently.
- Member-specific work proceeds from mocks and sample payloads.

